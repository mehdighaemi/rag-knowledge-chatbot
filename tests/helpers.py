import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.chatbot import Chatbot, LLMMock  # noqa: E402
from app.core import ingest_directory  # noqa: E402
from app.server import App  # noqa: E402


def make_bot(llm_mode: str = "ok") -> Chatbot:
    index, _ = ingest_directory(ROOT / "knowledge")
    return Chatbot(index, LLMMock(llm_mode))


def make_app(llm_mode: str = "ok") -> App:
    return App(make_bot(llm_mode), web_secret="test-web-secret",
               whatsapp_secret="test-whatsapp-secret",
               admin_secret="test-admin-secret",
               service_secret="test-service-secret")
