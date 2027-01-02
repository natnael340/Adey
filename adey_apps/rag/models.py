from django.db import models, transaction
from django.db.models.functions import Now
from django.core.exceptions import ValidationError
from django.contrib.postgres.fields import ArrayField
from django.template.defaultfilters import slugify
from uuid import uuid4
from jsonschema import validate
from adey_apps.adey_commons.models import BaseModel
from adey_apps.rag.skills.base import validate_skill_config
from adey_apps.rag.constants import STANDARD_GREETING, WIDGET_PREFERENCE_SCHEMA
from adey_apps.rag.db import is_indexed
from adey_apps.rag.fields import EncryptedJSONField

# Create your models here.
class MessageTypeChoices(models.TextChoices):
    AI = "AI", "AI"
    HUMAN = "HUMAN", "HUMAN"
    AGENT = "AGENT", "AGENT"
    SYSTEM = "SYSTEM", "SYSTEM"


class Resource(BaseModel):
    class DocumentTypeChoices(models.TextChoices):
        PDF = "PDF", "PDF"
        TXT = "TXT", "TXT"
        CSV = "CSV", "CSV"
        HTML = "HTML", "HTML"
        JSON = "JSON", "JSON"
        MD = "MD", "MD"
        URL = "URL", "URL"

    class BuildStatusChoices(models.TextChoices):
        WAITING = "waiting", "Waiting"
        BUILDING = "building", "Building"
        REVIEW = "review", "Looks internal, waits for the owner"
        LIVE = "live", "Live"
        FAILED = "failed", "Failed"

    name = models.CharField(max_length=256)
    slug = models.SlugField(max_length=256, blank=True)
    document = models.FileField()
    document_type = models.CharField(max_length=5, choices=DocumentTypeChoices.choices, default=DocumentTypeChoices.TXT)
    chat = models.ForeignKey(to="rag.Chat", on_delete=models.CASCADE)
    is_internal = models.BooleanField("Internal", default=False)
    internal_hint = models.CharField(max_length=100, blank=True, default="", editable=False)
    # the owner saw the hint and still wants customers to get answers from this document
    internal_accepted = models.BooleanField(default=False, editable=False)
    # Indexed passages carry the version of the file they came from; retrieval ignores any other version.
    version = models.UUIDField(default=uuid4, editable=False)
    # the version in the search index, which keeps answering until `version` is built
    live_version = models.UUIDField(null=True, editable=False)
    build_status = models.CharField(
        max_length=8, choices=BuildStatusChoices.choices, default=BuildStatusChoices.WAITING, editable=False
    )
    build_progress = models.PositiveSmallIntegerField(default=0, editable=False)
    build_error = models.CharField(max_length=200, blank=True, default="", editable=False)
    build_attempts = models.PositiveSmallIntegerField(default=0, editable=False)
    # last sign of life of a build, or the time of the last failed try
    build_seen = models.DateTimeField(null=True, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("slug", "chat"), name="unique_together_slug_and_chat"
            )
        ]


    @transaction.atomic
    def save(self, **kwargs) -> None:
        if not self.slug:
            # nothing is left of an Amharic or Arabic name
            self.slug = slugify(self.name) or uuid4().hex[:8]
        if self.pk and "update_fields" not in kwargs:
            # a build may have gone live since this object was loaded
            stored = Resource.objects.select_for_update().filter(pk=self.pk).first()
            if stored:
                self.live_version = stored.live_version
                # a build that died right after its swap left its passages in the index, but not its version here
                if stored.build_attempts and is_indexed(str(self.chat.identifier), str(stored.version)):
                    self.live_version = stored.version
        replaced = self.document and not self.document._committed
        if replaced:
            self.version = uuid4()
            if self.pk:
                self.internal_hint = ""
                self.internal_accepted = False
        if replaced or self.is_internal:
            self.queue_build()
        if self.is_internal:
            self.live_version = None
        super().save(**kwargs)
        # Keep the history cutoff even if this file is subsequently deleted.
        if self.is_internal or replaced:
            Chat.objects.filter(pk=self.chat_id).update(updated=Now())

    def queue_build(self) -> None:
        self.build_status = self.BuildStatusChoices.WAITING
        self.build_progress = self.build_attempts = 0
        self.build_error = ""
        self.build_seen = None

    @property
    def previous_live(self) -> bool:
        return self.live_version not in (None, self.version)

    def __str__(self) -> str:
        return f"{self.chat} - {self.slug}"
    
class AssistantCharacter(models.Model):
    name = models.CharField(max_length=256)
    slug = models.SlugField(max_length=300, blank=True)

    def save(self, **kwargs) -> None:
        if not self.slug:
            self.slug = slugify(self.name)
        return super().save(**kwargs) 


class Chat(BaseModel):

    class StatusChoices(models.TextChoices):
        PREPARED = "prepared", "PREPARED"
        READY = "ready", "READY"
        FINISHED = "finished", "FINISHED"
        FAILED = "failed", "FAILED"

    class WidgetLanguageChoices(models.TextChoices):
        ENGLISH = "en", "English"
        POLISH = "pl", "Polski"
        AMHARIC = "am", "አማርኛ"
        ARABIC = "ar", "العربية"
        SPANISH = "es", "Español"
        FRENCH = "fr", "Français"

    class WidgetPositionChoices(models.TextChoices):
        RIGHT = "right", "Bottom right"
        LEFT = "left", "Bottom left"
    
    identifier = models.UUIDField(
        "Identifier", unique=True, db_index=True, editable=False, default=uuid4
    )
    name = models.CharField("Chat name", max_length=255)
    slug = models.SlugField("Slug", blank=True)
    business_name = models.CharField("Business name", max_length=256)
    business_description = models.TextField("Business description")
    assistant_name = models.CharField("Assistant name", max_length=256)
    assistant_picture = models.ImageField("Assistant picture", null=True, blank=True)
    assistant_characters = models.ManyToManyField(verbose_name="Assistant Characters", to=AssistantCharacter, blank=True)
    assistant_role = models.CharField(max_length=256, blank=True)
    allowed_urls = ArrayField(models.URLField(max_length=255), blank=True, default=list)
    intro_text = models.TextField(default=STANDARD_GREETING["en"])
    workspace = models.ForeignKey(to="users.Workspace", on_delete=models.CASCADE)
    user = models.ForeignKey(to="users.User", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField("Status", max_length=8, choices=StatusChoices.choices, default="prepared")
    widget_preference = models.ForeignKey(
        to="rag.WidgetPreference", on_delete=models.SET_NULL, blank=True, null=True
    )
    widget_language = models.CharField(max_length=5, choices=WidgetLanguageChoices.choices, default=WidgetLanguageChoices.ENGLISH)
    widget_position = models.CharField(max_length=5, choices=WidgetPositionChoices.choices, default=WidgetPositionChoices.RIGHT)
    reply_languages = ArrayField(
        models.CharField(max_length=5, choices=WidgetLanguageChoices.choices), blank=True, default=list
    )
    # by language code; intro_text is the greeting in widget_language
    greetings = models.JSONField(blank=True, default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("slug", "workspace"), name="unique_together_slug_and_workspace"
            )
        ]

    def save(self, **kwargs) -> None:
        if not self.slug:
            self.slug = slugify(self.name)
        return super().save(**kwargs)
    
    def __str__(self) -> str:
        return self.slug

    @property
    def languages(self) -> list[str]:
        return list(dict.fromkeys([self.widget_language, *self.reply_languages]))

    def greeting(self, language: str) -> str:
        text = self.intro_text if language == self.widget_language else self.greetings.get(language, "")
        if not text.strip() or text in STANDARD_GREETING.values():
            return STANDARD_GREETING[language]
        return text

    def session_language(self, session_id: str) -> str:
        """The last language that was clear in this conversation, or the default."""
        known = self.message_set.filter(session_id=session_id, language__in=self.languages)
        return known.order_by("-id").values_list("language", flat=True).first() or self.widget_language


class Message(BaseModel):
    ANONYMOUS = "Anonymous"
    session_id = models.CharField("Session ID", max_length=256)
    username = models.CharField("Username", max_length=128, default=ANONYMOUS)
    message = models.TextField("Message")
    message_type = models.CharField("Message type", choices=MessageTypeChoices.choices, default=MessageTypeChoices.AI)
    chat = models.ForeignKey(to=Chat, on_delete=models.CASCADE)
    seen = models.BooleanField(default=False) 
    unanswered = models.BooleanField(default=False)
    client_id = models.CharField(max_length=64, null=True, blank=True)
    sources = models.JSONField(default=list, blank=True)
    delivery = models.CharField(max_length=12, default="", blank=True)
    # what the customer wrote in, blank when unclear; on the greeting, the widget's language
    language = models.CharField(max_length=5, default="", blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["chat", "session_id", "client_id", "message_type"], name="unique_widget_turn_sender",
                condition=models.Q(client_id__isnull=False),
            )
        ]

    def __str__(self) -> str:
        return f"{self.username} - {self.session_id}"
    
    def save(self, **kwargs) -> None:
        if self.message_type == MessageTypeChoices.HUMAN:
            self.seen = True
        return super().save(**kwargs)


class WidgetPreference(BaseModel):
    identifier = models.UUIDField(
        "Identifier", unique=True, db_index=True, editable=False, default=uuid4
    )
    name = models.CharField("Name", max_length=256)
    preferences = models.JSONField("Preferences", default=dict)
    is_public = models.BooleanField("Is Public", default=False)
    is_default = models.BooleanField("Is Default", default=False)

    def _check_preferences(self):
        try:
            validate(instance=self.preferences, schema=WIDGET_PREFERENCE_SCHEMA)
        except Exception as e:
            raise ValidationError("Preference validation failed")
        
    def save(self, *args, **kwargs) -> None:
        self._check_preferences()

        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class ChatSkill(BaseModel):
    chat = models.ForeignKey(to=Chat, on_delete=models.CASCADE)
    key = models.CharField(max_length=128)
    config = EncryptedJSONField(default=dict)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("chat", "key"), name="unique_together_chat_and_skill_key")
        ]

    def clean(self):
        try:
            validate_skill_config(self.key, self.config)
        except ValidationError as e:
            # non-field errors: the admin form has no config input to attach them to
            raise ValidationError([f"{field}: {msg}" for field, msgs in e.message_dict.items() for msg in msgs])

    def __str__(self) -> str:
        return f"{self.chat} - {self.key}"


class HumanHandOff(BaseModel):
    session_id = models.CharField("Session ID", max_length=256)
    bot = models.ForeignKey(to=Chat, verbose_name="Bot", on_delete=models.CASCADE)
    is_handoff = models.BooleanField("Is Handoff", default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("session_id", "bot"), name="unique_together_session_and_bot"
            )
        ]

    def __str__(self) -> str:
        return f"{self.bot.slug} - {self.session_id} - {self.is_handoff}"


class PersonRequestReason(models.TextChoices):
    LIMIT_REACHED = "limit_reached", "Monthly limit reached"
    REQUESTED = "human_request", "Asked for a person"
    ANGRY = "angry", "Angry"
    REPEATED_FAILURE = "repeated_failure", "Repeated failure"


class PersonRequest(BaseModel):
    """A customer waiting for a person. The row exists only until someone takes over."""

    chat = models.ForeignKey(to=Chat, on_delete=models.CASCADE)
    session_id = models.CharField("Session ID", max_length=256)
    reason = models.CharField(max_length=32, choices=PersonRequestReason.choices)
    contact = models.TextField(blank=True)
    alerted_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("chat", "session_id"), name="unique_together_chat_and_waiting_session")
        ]

    def __str__(self) -> str:
        return f"{self.chat} - {self.session_id} - {self.reason}"
