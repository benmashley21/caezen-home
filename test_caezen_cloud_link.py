"""The sidebar has a Cloud chats link that opens claude.ai/code through the app's https-only link opener."""
from pathlib import Path

from caezen_git import open_web_link

APP = (Path(__file__).parent / "ui" / "app.js").read_text(encoding="utf-8")


def test_sidebar_links_to_claude_code_cloud_chats():
    assert 'const CLOUD_URL = "https://claude.ai/code";' in APP
    assert 'data-openurl="${CLOUD_URL}"' in APP
    assert ">Cloud chats<" in APP


def test_the_link_is_allowed_by_the_opener():
    opened = []
    assert open_web_link("https://claude.ai/code", opened.append)["ok"]
    assert opened == ["https://claude.ai/code"]
