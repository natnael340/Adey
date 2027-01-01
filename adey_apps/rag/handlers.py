from corsheaders.signals import check_request_enabled
import re
from django.conf import settings

def cors_allow_chatbot_request(sender, request, **kwargs):
    origin = request.headers.get("Origin", "")
    if origin in settings.FRONTEND_URLS:
        return True
    elif re.search(r"/rag/chat_bot/[0-9a-f-]+/$", request.path):
        return True

    return False
    

check_request_enabled.connect(cors_allow_chatbot_request, weak=False)