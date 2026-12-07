"""Local AI settings: which local model server to use, which model does which job, and the address safety check.

The values live in settings.json in the data folder (per machine) under local_ai_* keys, and any of them can be
overridden by an environment variable (CAEZEN_LOCAL_AI_<NAME>), so the MCP server also works outside the app. They
are read straight from the file: the Settings page entries come with the Settings section of the feature.
An access token is never stored in settings.json: it comes from CAEZEN_LOCAL_AI_TOKEN or Windows Credential Manager.
"""
import ipaddress
import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import caezen_data

MODES = ("off", "this", "other")
ENGINES = ("ollama", "openai")
TASKS = ("summarise", "extract", "classify", "draft", "search")  # search is the embedding model
DEFAULT_URLS = {"ollama": "http://127.0.0.1:11434", "openai": "http://127.0.0.1:1234"}
ENV_PREFIX = "CAEZEN_LOCAL_AI_"
TOKEN_ENV = ENV_PREFIX + "TOKEN"
CRED_TARGET = "CaezenHome/LocalAI"
LOCAL_SUFFIXES = (".localhost", ".local", ".lan", ".internal", ".home.arpa", ".ts.net")
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10",  # loopback, RFC1918, link-local, CGNAT (Tailscale)
    "::1/128", "fc00::/7", "fe80::/10"))


@dataclass(frozen=True)
class LocalConfig:
    mode: str = "off"
    engine: str = "ollama"
    url: str = ""  # as saved; "" means the engine's usual local address
    models: tuple = ()  # ((task, model), ...) with "" for not chosen

    def model(self, task: str) -> str:
        return dict(self.models).get(task, "")

    @property
    def base_url(self) -> str:
        url = self.url.strip() or (DEFAULT_URLS[self.engine] if self.mode == "this" else "")
        return url.rstrip("/")


def _settings_file() -> Path:
    return caezen_data.DATA_DIR / "settings.json"


def _pick(value, allowed, default):
    value = value.strip().lower() if isinstance(value, str) else value
    return value if value in allowed else default


def read_settings(settings_path=None) -> dict:
    """settings.json as a dict ({} when missing or unreadable), whatever keys it holds."""
    try:
        data = json.loads(Path(settings_path or _settings_file()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config(settings_path=None, environ=None) -> LocalConfig:
    """The saved local_ai_* settings with the environment overrides applied. Missing or bad values fall back to off."""
    env = os.environ if environ is None else environ
    data = read_settings(settings_path)

    def get(name):
        over = env.get(ENV_PREFIX + name.upper())
        return over if over is not None and over.strip() != "" else data.get("local_ai_" + name)

    url = get("url")
    models = []
    for task in TASKS:
        value = get("model_" + task)
        models.append((task, value.strip() if isinstance(value, str) else ""))
    return LocalConfig(mode=_pick(get("mode"), MODES, "off"), engine=_pick(get("engine"), ENGINES, "ollama"),
                       url=url.strip() if isinstance(url, str) else "", models=tuple(models))


def _local_name(host: str) -> bool:
    """A host name that is plausibly on this computer or its own network: a bare name, localhost or a local suffix. Plain
    http is not accepted for other names, because a public name could answer with a private address at the check and
    a different one at the connection (DNS rebinding)."""
    host = host.lower().rstrip(".")
    return "." not in host or host.endswith(LOCAL_SUFFIXES)


def _is_private(ip) -> bool:
    ip = ipaddress.ip_address(ip)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in PRIVATE_NETWORKS if net.version == ip.version)


def check_address(url: str, resolve=socket.getaddrinfo) -> tuple:
    """(ok, reason). Plain http only when the host is on this computer or a private network (loopback, RFC1918,
    link-local, Tailscale/CGNAT); anything else must be https. reason is "" when ok."""
    try:
        parts = urlsplit((url or "").strip())
        host, _ = parts.hostname, parts.port
    except ValueError:
        return False, "That address is not valid."
    if parts.scheme not in ("http", "https") or not host:
        return False, "The address must start with http:// or https:// and name a computer."
    if parts.username or parts.password:
        return False, "Leave the user name and password out of the address; use the access token instead."
    if parts.scheme == "https":
        return True, ""
    try:
        found = {str(ipaddress.ip_address(host.split("%")[0]))}  # an address as typed needs no lookup
    except ValueError:
        found = None
        if not _local_name(host):
            return False, (f"'{host}' is a name on the internet, so the address must use https://. For plain http use an IP "
                           "address, localhost, or a local name (one word, or ending .local, .lan, .internal or .ts.net).")
    try:
        found = found or {info[4][0].split("%")[0] for info in resolve(host, None)}
    except OSError:
        return False, f"Cannot find the computer '{host}'."
    outside = sorted(ip for ip in found if not _is_private(ip))
    if not found or outside:
        return False, (f"'{host}' is not on this computer or a private network, so the address must use https:// "
                       "(plain http would send your files in the clear).")
    return True, ""


def display_url(url: str) -> str:
    """The address without any user name or password, for showing."""
    try:
        parts = urlsplit(url)
        if parts.username or parts.password:
            host = parts.netloc.rsplit("@", 1)[1]
            return parts._replace(netloc=host).geturl()
    except ValueError:
        pass
    return url


def problem(config: LocalConfig, resolve=socket.getaddrinfo) -> str:
    """Why the local model cannot be used with this config, or "" when it can be tried."""
    if config.mode == "off":
        return "Local AI is switched off in Caezen Home settings."
    if not config.base_url:
        return "No address for the other computer has been set."
    ok, reason = check_address(config.base_url, resolve)
    return "" if ok else reason


def get_token(environ=None, cred_read=None) -> str:
    """The access token: CAEZEN_LOCAL_AI_TOKEN, else Windows Credential Manager (CaezenHome/LocalAI), else ""."""
    env = os.environ if environ is None else environ
    if env.get(TOKEN_ENV, "").strip():
        return env[TOKEN_ENV].strip()
    try:
        if cred_read is None:
            import win32cred
            cred_read = lambda target: win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)["CredentialBlob"]
        blob = cred_read(CRED_TARGET)
    except Exception:  # pywin32 missing, or no credential stored
        return ""
    if isinstance(blob, bytes):
        blob = blob.decode("utf-16-le", "ignore")
    return (blob or "").strip()


def set_token(token: str) -> None:
    """Stores (or, when empty, removes) the access token in Windows Credential Manager."""
    import win32cred
    if not token.strip():
        try:
            win32cred.CredDelete(CRED_TARGET, win32cred.CRED_TYPE_GENERIC)
        except Exception:
            pass
        return
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": CRED_TARGET, "UserName": "token",
                         "CredentialBlob": token.strip(), "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE}, 0)
