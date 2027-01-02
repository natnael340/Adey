import copy

from django.core.files.uploadedfile import SimpleUploadedFile

import pytest
from rest_framework.exceptions import ValidationError
from adey_apps.rag.models import Resource
from adey_apps.rag.serializers import ChatDetailSerializer, ChatCreateSerializer, ResourceSerializer
from adey_apps.rag.tests.conftest import CHAT_DATA

pytestmark = pytest.mark.django_db

CHAT_CREATE_SERIALIZERS_FIELDS = [
    'identifier', 
    'name', 
    'slug', 
    'assistant_name', 
    "business_name",
    'business_description', 
    "assistant_picture_data",
    "assistant_characters",
    "assistant_role",
    "allowed_urls",
    "intro_text",
    "widget_language",
    "widget_position",
    "reply_languages",
    "greetings",
]

RESOURCE_SERIALIZER_FIELDS = ('name', 'slug', 'document', 'document_type', 'is_internal', 'internal_hint',
                              'build_status', 'build_progress', 'build_error', 'previous_live')
RESOURCE_SERIALIZER_DATA = {
    'name': 'Test Resource',
    'slug': 'test-resource',
    'document': 'Sample document content',
    'document_type': 'TXT',
}


@pytest.fixture
def setup_resource_serializer_data():
    data = copy.copy(RESOURCE_SERIALIZER_DATA)
    data['document'] = SimpleUploadedFile(
        name='test.txt',
        content=RESOURCE_SERIALIZER_DATA['document'].encode(),
        content_type='text/plain'
    )

    return data


def test_chat_create_serializer_has_correct_fields():
    assert set(ChatCreateSerializer.Meta.fields) == set(CHAT_CREATE_SERIALIZERS_FIELDS)


def test_chat_create_serializer_create_chat_instance_for_correct_data(rf, user):
    request = rf.get("/")
    request.user = user
    serializer = ChatCreateSerializer(data=CHAT_DATA, context={"request": request})
    assert serializer.is_valid()
    instance = serializer.save()

    assert instance.name == CHAT_DATA["name"]
    assert instance.assistant_name == CHAT_DATA["assistant_name"]
    assert instance.business_name == CHAT_DATA["business_name"]
    assert instance.business_description == CHAT_DATA["business_description"]
    assert all(character.name in CHAT_DATA["assistant_characters"] for character in instance.assistant_characters.all())
    assert (instance.workspace, instance.user) == (user.workspaces.get(), user)
    

@pytest.mark.parametrize("picture", [{"assistant_picture_data": ""}, {}])
def test_chat_create_serializer_allows_missing_picture(rf, user, picture):
    request = rf.get("/")
    request.user = user
    data = {k: v for k, v in CHAT_DATA.items() if k != "assistant_picture_data"} | picture
    serializer = ChatCreateSerializer(data=data, context={"request": request})
    assert serializer.is_valid(), serializer.errors
    assert not serializer.save().assistant_picture


def test_resource_serializer_has_correct_fields():
    assert set(ResourceSerializer.Meta.fields) == set(RESOURCE_SERIALIZER_FIELDS), (
        "Serializer fields should match expected fields"
    )


def test_resource_serializer_deserializer_instance_correctly(resource):
    serializer = ResourceSerializer(instance=resource)
    
    assert serializer.data['name'] == resource.name
    assert serializer.data['slug'] == resource.slug
    assert serializer.data['document'] == resource.document.url
    assert serializer.data['document_type'] == resource.document_type


def test_resource_serializer_successfully_serialize_data(setup_resource_serializer_data):
    serializer = ResourceSerializer(data=setup_resource_serializer_data)
    
    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data['name'] == RESOURCE_SERIALIZER_DATA['name']
    assert serializer.validated_data['slug'] == RESOURCE_SERIALIZER_DATA['slug']
    assert serializer.validated_data['document'] == setup_resource_serializer_data['document']
    assert serializer.validated_data['document_type'] == RESOURCE_SERIALIZER_DATA['document_type']


@pytest.mark.parametrize("field, error", [("name", "This field is required."), ("document", "No file was submitted.")])
def test_resource_serializer_validates_required_fields(field, setup_resource_serializer_data, error):
    data = copy.copy(setup_resource_serializer_data)
    data.pop(field) 
    
    serializer = ResourceSerializer(data=data)

    with pytest.raises(ValidationError, match=fr"{error}"):
        serializer.is_valid(raise_exception=True)


def test_resource_serializer_document_type_have_default_value(setup_resource_serializer_data):
    data = copy.copy(setup_resource_serializer_data)
    data.pop('document_type')
    
    serializer = ResourceSerializer(data=data)
    
    assert serializer.is_valid()
    assert serializer.validated_data['document_type'] == Resource.DocumentTypeChoices.TXT


def test_resource_serializer_allows_blank_slug(setup_resource_serializer_data):
    data = copy.copy(setup_resource_serializer_data)
    data.pop('slug')
    
    serializer = ResourceSerializer(data=data)
    
    assert serializer.is_valid()
    assert "slug" not in serializer.validated_data


@pytest.mark.parametrize("value", ["invalid_slug!", "slug with space"])
def test_resource_serializer_raise_error_for_invalid_slug_value(value, setup_resource_serializer_data):
    data = copy.copy(setup_resource_serializer_data)
    data['slug'] = value
    
    serializer = ResourceSerializer(data=data)
    
    with pytest.raises(ValidationError, match=r"Enter a valid \"slug\" consisting of letters, numbers, underscores or hyphens."):
        serializer.is_valid(raise_exception=True)


def test_resource_serializer_raise_error_for_invalid_document_type(setup_resource_serializer_data):
    data = copy.copy(setup_resource_serializer_data)
    data['document_type'] = "DUMMY"
    
    serializer = ResourceSerializer(data=data)
    
    with pytest.raises(ValidationError, match=r"\"DUMMY\" is not a valid choice."):
        serializer.is_valid(raise_exception=True)


def test_resource_serializer_create_instance_correctly(rf, chat_factory, user_with_password, setup_resource_serializer_data):
    chat = chat_factory(user=user_with_password, status='prepared')

    # Building a multipart body from the data would consume the uploaded file;
    # the serializer only needs request.chat.
    request = rf.post('/')
    request.chat = chat

    serializer = ResourceSerializer(data=setup_resource_serializer_data, context={'request': request})
    
    assert serializer.is_valid(), serializer.errors
    resource = serializer.save()
    
    assert resource.name == RESOURCE_SERIALIZER_DATA['name']
    assert resource.slug == RESOURCE_SERIALIZER_DATA['slug']
    assert resource.document.open().read().decode("utf-8") == RESOURCE_SERIALIZER_DATA["document"]
    assert resource.document_type == RESOURCE_SERIALIZER_DATA['document_type']
    assert resource.build_status == 'waiting'

@pytest.mark.parametrize("name, content, expected", [
    ("faq.md", b"# FAQ\nShipping takes 3 days.", Resource.DocumentTypeChoices.MD),
    ("prices.csv", b"plan,price\nGold,450\nSilver,300\n", Resource.DocumentTypeChoices.CSV),
    ("hours.json", b'{"open": "9:00", "close": "17:00"}', Resource.DocumentTypeChoices.JSON),
    ("page.HTML", b"<html><body><h1>About</h1><p>We fix phones.</p></body></html>", Resource.DocumentTypeChoices.HTML),
    ("notes.txt", b"Plain notes.", Resource.DocumentTypeChoices.TXT),
])
def test_resource_serializer_sets_document_type_from_extension(name, content, expected, setup_resource_serializer_data):
    data = {**setup_resource_serializer_data, "document": SimpleUploadedFile(name, content)}
    data.pop("document_type")

    serializer = ResourceSerializer(data=data)

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["document_type"] == expected


def test_resource_serializer_rejects_binary_renamed_to_text_extension(setup_resource_serializer_data):
    data = {**setup_resource_serializer_data, "document": SimpleUploadedFile("evil.md", b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")}

    serializer = ResourceSerializer(data=data)

    assert not serializer.is_valid()
    assert "does not match its .md extension" in str(serializer.errors["document"])


def test_resource_serializer_rejects_invalid_json(setup_resource_serializer_data):
    data = {**setup_resource_serializer_data, "document": SimpleUploadedFile("bad.json", b'{"open": ')}

    serializer = ResourceSerializer(data=data)

    assert not serializer.is_valid()
    assert "Invalid JSON file." in str(serializer.errors["document"])


def test_chat_create_serializer_rejects_unknown_widget_settings(rf, user):
    request = rf.get("/")
    request.user = user
    data = CHAT_DATA | {"widget_language": "xx", "widget_position": "middle", "intro_text": ""}
    serializer = ChatCreateSerializer(data=data, context={"request": request})
    assert not serializer.is_valid()
    assert set(serializer.errors) == {"widget_language", "widget_position", "intro_text"}


def test_bot_page_from_before_the_release_still_gets_a_tools_list(chat):
    assert ChatDetailSerializer(chat).data["tools"] == []


@pytest.mark.parametrize("field, value, valid", [
    ("reply_languages", ["pl", "am"], True),
    ("reply_languages", [], True),
    ("reply_languages", ["xx"], False),
    ("greetings", {"pl": "Cześć!", "am": ""}, True),
    ("greetings", {"xx": "Hi"}, False),
    ("greetings", {"pl": ["Hi"]}, False),
])
def test_language_settings_are_checked(rf, user, field, value, valid):
    request = rf.get("/")
    request.user = user
    serializer = ChatCreateSerializer(data=CHAT_DATA | {field: value}, context={"request": request})
    assert serializer.is_valid() is valid
    if valid:
        assert ChatDetailSerializer(serializer.save()).data[field] == value
    else:
        assert set(serializer.errors) == {field}
