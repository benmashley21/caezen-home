import json
import socket

import pytest

import caezen_local_config as cfg


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_defaults_are_off_when_no_file(tmp_path):
    c = cfg.load_config(tmp_path / "none.json", {})
    assert c.mode == "off" and c.engine == "ollama" and c.model("summarise") == ""
    assert "switched off" in cfg.problem(c)


def test_reads_settings_and_default_url(tmp_path):
    f = write(tmp_path / "s.json", {"local_ai_mode": "this", "local_ai_model_summarise": " small ", "local_ai_model_search": "embed"})
    c = cfg.load_config(f, {})
    assert c.mode == "this" and c.base_url == "http://127.0.0.1:11434"
    assert c.model("summarise") == "small" and c.model("search") == "embed" and c.model("draft") == ""
    f = write(tmp_path / "s2.json", {"local_ai_mode": "this", "local_ai_engine": "openai"})
    assert cfg.load_config(f, {}).base_url == "http://127.0.0.1:1234"


def test_environment_overrides_settings(tmp_path):
    f = write(tmp_path / "s.json", {"local_ai_mode": "off", "local_ai_url": "http://10.0.0.5:11434"})
    c = cfg.load_config(f, {"CAEZEN_LOCAL_AI_MODE": "other", "CAEZEN_LOCAL_AI_MODEL_DRAFT": "d1", "CAEZEN_LOCAL_AI_ENGINE": "OpenAI"})
    assert (c.mode, c.engine, c.base_url, c.model("draft")) == ("other", "openai", "http://10.0.0.5:11434", "d1")


@pytest.mark.parametrize("bad", ["", "maybe", 5, None])
def test_bad_mode_means_off(tmp_path, bad):
    f = write(tmp_path / "s.json", {"local_ai_mode": bad})
    assert cfg.load_config(f, {}).mode == "off"


def test_unreadable_settings_file(tmp_path):
    (tmp_path / "s.json").write_text("{not json", encoding="utf-8")
    assert cfg.load_config(tmp_path / "s.json", {}).mode == "off"
    write(tmp_path / "list.json", [1])
    assert cfg.load_config(tmp_path / "list.json", {}).mode == "off"


def fake_resolve(table):
    def resolve(host, port):
        if host not in table:
            raise socket.gaierror("no such host")
        return [(0, 0, 0, "", (ip, 0)) for ip in table[host]]
    return resolve


@pytest.mark.parametrize("url,ok", [
    ("http://127.0.0.1:11434", True), ("http://localhost:11434", True), ("http://[::1]:11434", True),
    ("http://10.1.2.3", True), ("http://172.16.0.1", True), ("http://172.31.255.255", True), ("http://192.168.1.20:1234", True),
    ("http://169.254.10.1", True), ("http://100.64.0.1", True), ("http://100.127.255.254", True),
    ("http://[fd12:3456::1]", True), ("http://[fe80::1]", True), ("http://[::ffff:192.168.0.4]", True),
    ("http://172.32.0.1", False), ("http://100.128.0.1", False), ("http://100.63.255.255", False), ("http://8.8.8.8", False),
    ("http://[2001:db8::1]", False), ("http://example.com", False), ("http://mixed.example", False),
    ("https://example.com", True), ("https://8.8.8.8:443", True),
    ("ftp://127.0.0.1", False), ("127.0.0.1:11434", False), ("http://", False), ("", False), ("http://user:pw@127.0.0.1", False),
])
def test_address_matrix(url, ok):
    resolve = fake_resolve({"localhost": ["127.0.0.1", "::1"], "example.com": ["93.184.216.34"], "mixed.example": ["10.0.0.1", "8.8.4.4"]})
    good, reason = cfg.check_address(url, resolve)
    assert good is ok
    assert (reason == "") is ok


def test_address_reasons_are_clear():
    assert "https" in cfg.check_address("http://8.8.8.8", fake_resolve({}))[1]
    assert "Cannot find" in cfg.check_address("http://nowhere", fake_resolve({}))[1]
    assert "name on the internet" in cfg.check_address("http://nowhere.invalid", fake_resolve({}))[1]


def test_problem_needs_an_address_for_other():
    assert "address" in cfg.problem(cfg.LocalConfig(mode="other"))
    assert cfg.problem(cfg.LocalConfig(mode="this")) == ""


def test_token_from_env_first_then_credential_manager():
    assert cfg.get_token({"CAEZEN_LOCAL_AI_TOKEN": " abc "}, cred_read=lambda t: "zzz") == "abc"
    seen = []
    assert cfg.get_token({}, cred_read=lambda t: seen.append(t) or "pw".encode("utf-16-le")) == "pw"
    assert seen == ["CaezenHome/LocalAI"]


def test_token_missing_is_empty():
    def none(target):
        raise OSError("not found")
    assert cfg.get_token({}, cred_read=none) == ""


@pytest.mark.parametrize("url,ok", [
    ("http://nas", True), ("http://nas.local:11434", True), ("http://box.tailnet-1.ts.net", True), ("http://pc.lan", True),
    ("http://rebind.example.com", False),  # resolves to a private address, but a public name could change its answer
    ("http://evil", False), ("http://public.local", False),  # a local-looking name that resolves to a public address
])
def test_http_names_must_look_local_and_resolve_private(url, ok):
    resolve = fake_resolve({"nas": ["192.168.1.9"], "nas.local": ["192.168.1.9"], "box.tailnet-1.ts.net": ["100.64.0.7"],
                            "pc.lan": ["10.0.0.2"], "rebind.example.com": ["10.0.0.3"], "evil": ["8.8.8.8"], "public.local": ["8.8.4.4"]})
    assert cfg.check_address(url, resolve)[0] is ok


def test_display_url_hides_credentials():
    assert cfg.display_url("http://user:pw@10.0.0.1:11434/x") == "http://10.0.0.1:11434/x"
    assert cfg.display_url("http://10.0.0.1:11434") == "http://10.0.0.1:11434"
