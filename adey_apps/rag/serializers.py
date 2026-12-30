import json
import logging
import time
import base64
from datetime import datetime
import magic

from rest_framework import serializers
from django.http import Http404
from django.conf import settings
from django.core.files.base import ContentFile
from django.db.models.functions import TruncDate
from django.db.models import Count
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import FileExtensionValidator

from adey_apps.rag.ingest import find_internal_hint, load_resource
from adey_apps.rag.skills.base import SkillRegistry, validate_skill_config
from adey_apps.rag.models import Chat, ChatSkill, Resource, Message, AssistantCharacter, MessageTypeChoices, AgentTool, WidgetPreference, HumanHandOff
from adey_apps.adey_commons.serializers import ManyToManyListField, SessionDefault, BotDefault

logger = logging.getLogger(__name__)


class AssistantCharacterSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssistantCharacter
        fields = ('name',)




class ChatSerializer(serializers.ModelSerializer):
    identifier = serializers.UUIDField(read_only=True)
    assistant_picture_url = serializers.SerializerMethodField()
    assistant_characters = AssistantCharacterSerializer(many=True)
    resources = serializers.SerializerMethodField(read_only=True)
    conversations = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Chat
        fields = (
            'identifier', 
            'name', 
            'slug', 
            "business_name",
            'business_description',
            'assistant_name',
            "assistant_role", 
            "assistant_characters",
            "assistant_picture_url",
            "resources",
            "conversations",
            "allowed_urls",
            "status",
        )

    def get_assistant_picture_url(self, instance):
        if instance.assistant_picture:
            request = self.context.get("request", None)
            if request:
                return request.build_absolute_uri(instance.assistant_picture.url)
            return instance.assistant_picture.url

        return ""
    
    def get_resources(self, instance):
        return instance.resource_set.count()
    
    def get_conversations(self, instance):
        return instance.message_set.count()
    
    def validate(self, attrs):
        attrs['user'] = self.context.get('request').user
        return super().validate(attrs)



class ChatCreateSerializer(serializers.ModelSerializer):
    assistant_picture_data = serializers.CharField(write_only=True, required=False, allow_blank=True)
    assistant_characters = ManyToManyListField(child=serializers.CharField(), bf_name="name")

    class Meta:
        model = Chat
        fields = (
            'identifier', 
            'name', 
            'slug', 
            'assistant_name', 
            "assistant_role",
            'business_description', 
            'assistant_picture_data', 
            'business_name', 
            'assistant_characters',
            "allowed_urls",
            "intro_text",
            "widget_language",
            "widget_position",
        )

    def get_assistant_picture_url(self, instance):
        return instance.assistant_picture.url
        
    def validate_assistant_picture_data(self, value: str):
        if value and value.startswith("data:image/"):
            extension = value.split(";")[0].split("/")[1]
            if extension not in settings.ALLOWED_IMAGE_EXTENSIONS:
                raise serializers.ValidationError(f"{extension} is not allowed.")
            return value
        elif value and not value.startswith("data:image/"):
            raise serializers.ValidationError("invalid image data.")
        else:
            return value 

    def create(self, validated_data):

        validated_data['user'] = self.context.get('request').user
        picture = validated_data.pop("assistant_picture_data", None)
        if picture:
            file_format, data = picture.split(";base64,")
            file_name = str(int(time.time()))
            extension = file_format.split("/")[1]
            validated_data["assistant_picture"] = ContentFile(base64.b64decode(data), f"{file_name}.{extension}")
        
        assistant_characters = validated_data.pop("assistant_characters", [])
        instance = super().create(validated_data)
        characters = []
        for character in assistant_characters:
            characters.append(AssistantCharacter.objects.create(name=character))

        instance.assistant_characters.set(characters)
            
        return instance
    
    def update(self, instance, validated_data):
        assistant_characters = validated_data.pop("assistant_characters", [])
        characters = []
        for character in assistant_characters:
            characters.append(AssistantCharacter.objects.create(name=character))
            
        instance.assistant_characters.set(characters)
        
        return super().update(instance, validated_data)
    

EXTENSION_TYPES = {
    "pdf": Resource.DocumentTypeChoices.PDF,
    "txt": Resource.DocumentTypeChoices.TXT,
    "md": Resource.DocumentTypeChoices.MD,
    "markdown": Resource.DocumentTypeChoices.MD,
    "csv": Resource.DocumentTypeChoices.CSV,
    "json": Resource.DocumentTypeChoices.JSON,
    "html": Resource.DocumentTypeChoices.HTML,
    "htm": Resource.DocumentTypeChoices.HTML,
}


class ResourceSerializer(serializers.ModelSerializer):
    name = serializers.CharField(max_length=256)
    slug = serializers.SlugField(max_length=256, required=False, allow_blank=True)
    document = serializers.FileField(
        allow_empty_file=False,
        validators=[FileExtensionValidator(allowed_extensions=list(EXTENSION_TYPES))],
    )
    document_type = serializers.ChoiceField(choices=Resource.DocumentTypeChoices, default=Resource.DocumentTypeChoices.TXT)
    
    class Meta:
        model = Resource
        fields = ('name', 'slug', 'document', "document_type", "is_internal", "internal_hint")
        read_only_fields = ("internal_hint",)

    
    def create(self, validated_data):
        chat = self.context.get("request").chat
        chat.status = "ready"
        chat.save()

        validated_data["chat"] = chat

        return self.scan(super().create(validated_data))

    def update(self, instance, validated_data):
        # a multipart PUT turns a missing checkbox into False, which would silently publish the document
        if "is_internal" not in self.initial_data:
            validated_data.pop("is_internal", None)
        file_changed = "document" in validated_data
        published = instance.is_internal and not validated_data.get("is_internal", True)
        instance = super().update(instance, validated_data)
        if file_changed or published:
            instance.chat.status = "ready"
            instance.chat.save()
        return self.scan(instance) if file_changed or "name" in validated_data else instance

    def scan(self, instance):
        try:
            instance.internal_hint = find_internal_hint(instance, load_resource(instance))
        except Exception:
            # an unreadable file fails the build too, so nothing from it reaches customers
            logger.exception("could not scan resource=%s", instance.pk)
            instance.internal_hint = ""
        instance.save(update_fields=["internal_hint"])
        return instance

    def validate(self, attrs):
        attrs = super().validate(attrs)

        if 'document' not in attrs:
            return attrs
        file = attrs['document']
        initial_bytes = file.read(2048)
        file.seek(0)  # reset pointer for further processing
        detected_mime = magic.from_buffer(initial_bytes, mime=True)

        # libmagic can't tell markdown/csv from plain text, so the extension picks the type and the content must agree
        extension = file.name.rsplit(".", 1)[-1].lower()
        document_type = EXTENSION_TYPES[extension]
        if document_type == Resource.DocumentTypeChoices.PDF:
            content_matches = detected_mime == "application/pdf"
        else:
            content_matches = detected_mime.startswith("text/") or detected_mime == "application/json"
        if not content_matches:
            raise serializers.ValidationError({
                'document': f'File content ({detected_mime}) does not match its .{extension} extension.'
            })

        if document_type == Resource.DocumentTypeChoices.JSON:
            try:
                json.loads(file.read())
            except ValueError:
                raise serializers.ValidationError({'document': 'Invalid JSON file.'})
            finally:
                file.seek(0)

        attrs['document_type'] = document_type
        return attrs

class ResourceReadSerializer(serializers.ModelSerializer):
    name = serializers.CharField(read_only=True)
    slug = serializers.SlugField(read_only=True)
    document = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = ('name', 'slug', 'document', 'is_internal', 'internal_hint')

    def get_document(self, instance: Resource):
        return instance.document.url

   
class MessageSerializer(serializers.ModelSerializer):
    """Customer-facing. Released widgets only know AI and HUMAN; `sender` carries the real type."""
    message_type = serializers.SerializerMethodField()
    sender = serializers.CharField(source="message_type", read_only=True)

    class Meta:
        model = Message
        fields = ("id", "username", "message", "message_type", "sender", "seen", "created", "client_id", "sources")

    def get_message_type(self, instance):
        is_customer = instance.message_type == MessageTypeChoices.HUMAN
        return (MessageTypeChoices.HUMAN if is_customer else MessageTypeChoices.AI).value

    def get_assistant_picture_url(self, instance):
        if instance.assistant_picture:
            request = self.context.get("request", None)
            if request:
                return request.build_absolute_uri(instance.assistant_picture.url)
            return instance.assistant_picture.url

        return ""
    
    def get_resources(self, instance):
        return instance.resource_set.count()

class SessionMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ("id", "message", "message_type", "created")
        read_only_fields = fields


class AgentReplySerializer(serializers.Serializer):
    message = serializers.CharField()


class MessageListSerializer(serializers.ModelSerializer):
    message_type = serializers.CharField(read_only=True)
    created = serializers.DateTimeField(format="%Y-%m-%d %H:%M:%S", read_only=True)
    username = serializers.CharField(read_only=True)
    session_id = serializers.CharField(read_only=True)
    message = serializers.CharField(read_only=True)
    chat = ChatSerializer(read_only=True)
    waiting = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        model = Message
        fields = ('username', 'message', 'message_type', "session_id", "chat", "created", "waiting")


class MessageAnalyticsSerializer(serializers.Serializer):
    date = serializers.SerializerMethodField(read_only=True)
    count = serializers.SerializerMethodField(read_only=True)


    def get_date(self, instance):
        if instance.get("date"):
            date = instance["date"]
            # date_obj = datetime.strptime(date, "%Y-%m-%d")

            return date.strftime("%b %d, %Y")
        
        return None

    def get_count(self, instance):
        return instance["count"] if instance.get("count") else 0
    
    @classmethod
    def setup_eager_loading(cls, queryset):
        queryset = queryset.annotate(date=TruncDate('created'))
        queryset = queryset.values('date').annotate(count=Count('id')).order_by('date')
        return queryset
        


class ChatBotAnalyticsSerializer(serializers.ModelSerializer):
    message_count = serializers.SerializerMethodField( read_only=True)
    message_data = serializers.SerializerMethodField( read_only=True)
    user_session_count = serializers.SerializerMethodField(read_only=True)
    class Meta:
        model = Chat
        fields = ("name", "message_count", "message_data", "user_session_count")


    def get_message_count(self, instance):
        return instance.message_set.filter(message_type=MessageTypeChoices.HUMAN).count()

    def get_message_data(self, instance):
        qs = MessageAnalyticsSerializer.setup_eager_loading(
            instance.message_set.all().filter(message_type=MessageTypeChoices.HUMAN)
            )
        return MessageAnalyticsSerializer(qs, many=True).data

    def get_user_session_count(self, instance):
        return instance.message_set.all().values(
            'session_id'
        ).annotate(count=Count('session_id')).count()


class AgentToolSerializer(serializers.ModelSerializer):
    name = serializers.CharField(read_only=True)
    slug = serializers.SlugField(read_only=True)

    class Meta:
        model = AgentTool
        fields = ('name', 'slug')


class WidgetPreferenceSerializer(serializers.ModelSerializer):

    class Meta:
        model = WidgetPreference
        fields = ("identifier", "name", "preferences")
        read_only_fields = ("identifier", "name", "preferences")



class ChatDetailSerializer(serializers.ModelSerializer):
    assistant_picture_url = serializers.SerializerMethodField()
    assistant_characters = AssistantCharacterSerializer(many=True)
    resources = serializers.SerializerMethodField()
    available_tools = serializers.SerializerMethodField()
    tools = AgentToolSerializer(many=True, read_only=True)
    preference = WidgetPreferenceSerializer(source="widget_preference", read_only=True)

    def get_available_tools(self, obj):
        tools = AgentTool.objects.filter(tool_type=AgentTool.ToolTypeChoices.RAG)
        return AgentToolSerializer(tools, many=True).data

    class Meta:
        model = Chat
        fields = (
            'identifier', 
            'name', 
            'slug', 
            "business_name",
            'business_description',
            'assistant_name',
            "assistant_role", 
            "assistant_characters",
            "assistant_picture_url",
            "resources",
            "allowed_urls",
            "status",
            "tools",
            "available_tools",
            "preference",
            "intro_text",
            "widget_language",
            "widget_position",
        )
        read_only_fields = (
            'identifier', 
            'name', 
            'slug', 
            "business_name",
            'business_description',
            'assistant_name',
            "assistant_role", 
            "assistant_characters",
            "assistant_picture_url",
            "resources",
            "allowed_urls",
            "status",
            "tools",
            "preference",
            "intro_text",
            "widget_language",
            "widget_position",
        )

    def get_assistant_picture_url(self, instance):
        if instance.assistant_picture:
            request = self.context.get("request", None)
            if request:
                return request.build_absolute_uri(instance.assistant_picture.url)
            return instance.assistant_picture.url

        return ""

    def get_resources(self, instance):
        return ResourceReadSerializer(instance.resource_set.all(), many=True).data


class ChatBotSerializer(serializers.Serializer):
    messages = serializers.SerializerMethodField(read_only=True)
    assistant_name = serializers.CharField(read_only=True)
    assistant_role = serializers.CharField(read_only=True)
    assistant_pic = serializers.SerializerMethodField(read_only=True)
    allowed_urls = serializers.ListField(read_only=True)
    unread_messages_count = serializers.SerializerMethodField(read_only=True)
    preference = WidgetPreferenceSerializer(source="widget_preference", read_only=True)
    intro_text = serializers.CharField(read_only=True)
    language = serializers.CharField(source="widget_language", read_only=True)
    position = serializers.CharField(source="widget_position", read_only=True)

    class Meta:
        model = Chat
        fields = ('messages', 'assistant_name', 'assistant_role', 'assistant_pic', "allowed_urls", "unread_messages_count", "preference", "intro_text", "language", "position")
        read_only_fields = fields

    def get_messages(self, obj):
        messages = obj.message_set.filter(session_id=self.context["session_id"]).order_by("created")
        return MessageSerializer(instance=messages, many=True).data

    def get_unread_messages_count(self, obj):
        return len(list(filter(lambda message: not message["seen"], self.get_messages(obj))))

    def get_assistant_pic(self, obj):
        if obj.assistant_picture:
            request = self.context.get("request", None)
            if request:
                return request.build_absolute_uri(obj.assistant_picture.url)
            return obj.assistant_picture.url
        return ""


class HumanHandOffSerializer(serializers.ModelSerializer):
    session_id = serializers.HiddenField(default=SessionDefault())
    bot = serializers.HiddenField(default=BotDefault())
    is_handoff = serializers.BooleanField()

    class Meta:
        model = HumanHandOff
        fields = ("session_id", "bot", "is_handoff")

SECRET_MASK = "••••"


def secret_fields(key: str) -> set[str]:
    skill = SkillRegistry.get(key)
    properties = skill.config_schema().get("properties", {}) if skill else {}
    return {name for name, prop in properties.items() if prop.get("format") == "password"}


def mask_secret(value: str) -> str:
    return SECRET_MASK + value[-4:] if len(value) > 8 else SECRET_MASK


def merge_config(key: str, stored: dict, incoming: dict) -> dict:
    """Changed fields over the stored config; a secret sent back masked keeps its stored value."""
    merged = {**stored, **incoming}
    for name in secret_fields(key) & stored.keys():
        if merged[name] == mask_secret(stored[name]):
            merged[name] = stored[name]
    return merged


class SkillCatalogSerializer(serializers.Serializer):
    key = serializers.CharField()
    description = serializers.CharField()
    default = serializers.BooleanField()
    config_schema = serializers.JSONField()


class ChatSkillSerializer(serializers.ModelSerializer):
    config = serializers.JSONField(required=False)

    class Meta:
        model = ChatSkill
        fields = ("id", "key", "is_active", "config")

    def validate_key(self, value):
        if self.instance and value != self.instance.key:
            raise serializers.ValidationError("The skill of an enrollment can't be changed.")
        return value

    def validate(self, attrs):
        key = self.instance.key if self.instance else attrs["key"]
        if self.instance is None and ChatSkill.objects.filter(chat=self.context["request"].chat, key=key).exists():
            raise serializers.ValidationError({"key": ["This skill is already enrolled."]})
        if self.instance is None or "config" in attrs:
            config = merge_config(key, self.instance.config if self.instance else {}, attrs.get("config") or {})
            try:
                validate_skill_config(key, config)
            except DjangoValidationError as e:
                raise serializers.ValidationError(e.message_dict)
            attrs["config"] = config
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        secrets = secret_fields(instance.key)
        data["config"] = {
            name: mask_secret(value) if name in secrets and isinstance(value, str) else value
            for name, value in instance.config.items()
        }
        return data
