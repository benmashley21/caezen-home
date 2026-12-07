import subprocess

import pytest

from caezen_local_guard import Guard, GuardError, allowed_roots, is_secret_name


@pytest.fixture
def world(short_tmp):
    home = short_tmp / "home"
    projects = home / "Projects"
    (projects / "app").mkdir(parents=True)
    (home / "Downloads").mkdir()
    (home / ".claude" / "projects" / "p1" / "memory").mkdir(parents=True)
    (short_tmp / "outside").mkdir()
    return home, projects, short_tmp / "outside"


def guard_for(home, projects):
    return Guard(allowed_roots({"projects_folder": str(projects)}, home))


def test_roots_are_projects_downloads_and_memory(world):
    home, projects, _ = world
    names = {r.name for r in allowed_roots({"projects_folder": str(projects)}, home)}
    assert names == {"Projects", "Downloads", "memory"}


def test_home_is_not_a_root_when_no_projects_folder_is_chosen(short_tmp):
    home = short_tmp / "h"
    (home / "Downloads").mkdir(parents=True)
    assert [r.name for r in allowed_roots({}, home)] == ["Downloads"]


def test_reads_text_inside_a_root(world):
    home, projects, _ = world
    f = projects / "app" / "log.txt"
    f.write_text("hello", encoding="utf-8")
    assert guard_for(home, projects).check_file(f) == f.resolve()


def test_refuses_outside_dotdot_and_relative(world):
    home, projects, outside = world
    (outside / "x.txt").write_text("x")
    g = guard_for(home, projects)
    for bad in (outside / "x.txt", projects / "app" / ".." / ".." / ".." / "outside" / "x.txt", "relative.txt", ""):
        with pytest.raises(GuardError):
            g.check_file(bad)


def test_refuses_a_junction_that_leaves_the_root(world):
    home, projects, outside = world
    (outside / "x.txt").write_text("x")
    link = projects / "app" / "jump"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    with pytest.raises(GuardError, match="outside"):
        guard_for(home, projects).check_file(link / "x.txt")


def test_a_memory_junction_into_another_folder_is_the_root(world):
    home, projects, outside = world
    (home / ".claude" / "projects" / "p1" / "memory").rmdir()
    (outside / "n.md").write_text("note")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(home / ".claude" / "projects" / "p1" / "memory"), str(outside)],
                   check=True, capture_output=True)
    g = guard_for(home, projects)
    assert g.check_file(home / ".claude" / "projects" / "p1" / "memory" / "n.md").name == "n.md"


@pytest.mark.parametrize("name", [".env", ".env.local", "prod.env", "aws-credentials.json", "cert.pem", "a.key", "x.pfx", "x.p12",
                                  "id_rsa", "id_rsa.pub", "id_ed25519", "my_secret_notes.txt", ".npmrc", ".pypirc", "SECRETS.md", ".netrc",
                                  "passwords.txt", "db_passwd.cfg", "vault.kdbx", "terraform.tfstate", "terraform.tfstate.backup",
                                  "prod.tfvars", "local.settings.json", "key.ppk", "store.jks", "app.keystore", "kubeconfig",
                                  "my-kubeconfig.yaml", "tokens.json", "api_token.json", "github_token.txt", "access_token",
                                  "x.token", "token"])
def test_secret_names_refused(world, name):
    home, projects, _ = world
    f = projects / "app" / name
    f.write_text("x")
    assert is_secret_name(f)
    with pytest.raises(GuardError, match="secrets"):
        guard_for(home, projects).check_file(f)


def test_git_internals_refused_but_plain_names_fine(world):
    home, projects, _ = world
    (projects / "app" / ".git").mkdir()
    (projects / "app" / ".git" / "config").write_text("x")
    with pytest.raises(GuardError):
        guard_for(home, projects).check_file(projects / "app" / ".git" / "config")
    assert not is_secret_name("app/environment.txt") and not is_secret_name("keyboard.txt")


def test_binary_and_size_cap(world):
    home, projects, _ = world
    b = projects / "app" / "data.bin"
    b.write_bytes(b"ab\0cd")
    big = projects / "app" / "big.txt"
    big.write_text("x" * 3000)
    g = Guard(allowed_roots({"projects_folder": str(projects)}, home), max_bytes=2048)
    with pytest.raises(GuardError, match="binary"):
        g.check_file(b)
    with pytest.raises(GuardError, match="limit"):
        g.check_file(big)


def test_missing_file(world):
    home, projects, _ = world
    with pytest.raises(GuardError, match="not a file"):
        guard_for(home, projects).check_file(projects / "app" / "nope.txt")


def test_glob_cap_and_skips(world):
    home, projects, _ = world
    for i in range(30):
        (projects / "app" / f"f{i:02}.log").write_text("x")
    g = guard_for(home, projects)
    with pytest.raises(GuardError, match="more than 25"):
        g.expand(str(projects / "app" / "*.log"))
    wide = Guard(g.roots, max_files=40)
    (projects / "app" / "creds.pem").write_text("x")
    files, notes = wide.expand(str(projects / "app" / "*.*"))
    assert len(files) == 30 and any("secrets" in n for n in notes)


def test_glob_no_match_and_named_secret_in_list(world):
    home, projects, _ = world
    g = guard_for(home, projects)
    with pytest.raises(GuardError, match="Nothing matches"):
        g.expand(str(projects / "app" / "*.zzz"))
    (projects / "app" / ".env").write_text("x")
    (projects / "app" / "a.txt").write_text("x")
    with pytest.raises(GuardError):
        g.expand([str(projects / "app" / "a.txt"), str(projects / "app" / ".env")])
    with pytest.raises(GuardError, match="No path"):
        g.expand([])


@pytest.mark.parametrize("folder", [".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker"])
def test_credential_folders_refused(world, folder):
    home, projects, _ = world
    (projects / "app" / folder).mkdir()
    f = projects / "app" / folder / "config"
    f.write_text("x")
    with pytest.raises(GuardError, match="secrets"):
        guard_for(home, projects).check_file(f)


@pytest.mark.parametrize("name", ["tokenizer.py", "token_utils.py", "keyboard.txt", "environment.md", "notes.txt"])
def test_ordinary_names_are_not_caught(world, name):
    assert not is_secret_name(name)


def test_glob_starting_outside_roots_is_refused_without_walking(world, monkeypatch):
    home, projects, outside = world
    g = guard_for(home, projects)
    import glob as globmod
    monkeypatch.setattr(globmod, "iglob", lambda *a, **k: pytest.fail("walked the disk"))
    for pattern in (r"C:\**\*.txt", str(outside / "*.txt"), str(projects / ".." / "**" / "*.txt"), "**/*.txt", "*.txt"):
        with pytest.raises(GuardError, match="does not start inside"):
            g.expand(pattern)


def test_glob_stops_early_and_counts_outside_matches_without_naming_them(world):
    home, projects, outside = world
    for i in range(30):
        (projects / "app" / f"f{i:02}.log").write_text("x")
    with pytest.raises(GuardError, match="more than 25"):
        guard_for(home, projects).expand(str(projects / "app" / "**" / "*.log"))
    (outside / "o.txt").write_text("x")
    link = projects / "app" / "jump"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    (projects / "app" / "ok.txt").write_text("x")
    files, notes = guard_for(home, projects).expand(str(projects / "app" / "**" / "*.txt"))
    assert [f.name for f in files] == ["ok.txt"]
    assert notes == ["1 matches outside the allowed folders were skipped."] and str(outside) not in " ".join(notes)
