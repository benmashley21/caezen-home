"""Tests for caezen_move_paths: extended-length paths and junctions past the 260-character limit. Windows only."""
import os
from pathlib import Path

import pytest

from caezen_move_paths import junction_target, long_path, make_junction

pytestmark = pytest.mark.skipif(os.name != "nt", reason="extended-length paths and junctions are Windows only")


def test_long_path_prefixes_an_absolute_path():
    assert long_path("C:\\Work\\Apps\\X") == "\\\\?\\C:\\Work\\Apps\\X"


def test_long_path_normalises_slashes_and_dots_because_the_prefix_turns_normalising_off():
    assert long_path("C:/Work/./Apps/../Apps/X") == "\\\\?\\C:\\Work\\Apps\\X"
    assert long_path(Path("C:\\Work\\Apps\\X")) == "\\\\?\\C:\\Work\\Apps\\X"


def test_long_path_leaves_an_already_prefixed_path_alone():
    prefixed = "\\\\?\\C:\\Work\\Apps\\X"
    assert long_path(prefixed) == prefixed


def test_long_path_uses_the_unc_form_for_a_share():
    assert long_path("\\\\server\\share\\dir\\X") == "\\\\?\\UNC\\server\\share\\dir\\X"


def test_make_junction_links_a_short_and_a_long_path(short_tmp):
    store = short_tmp / "store"
    store.mkdir()
    (store / "note.md").write_text("note", encoding="utf-8")

    short_link = short_tmp / "short-link"
    make_junction(short_link, store)
    assert os.path.isjunction(short_link)
    assert junction_target(short_link).lower() == str(store).lower()

    deep = short_tmp / ("L" * 240)  # a single name under the 255-character limit, past 260 with the rest of the path
    os.mkdir(long_path(deep))
    long_link = deep / "memory"
    assert len(str(long_link)) > 260
    make_junction(long_link, store)
    assert os.path.isjunction(long_path(long_link))
    assert junction_target(long_path(long_link)).lower() == str(store).lower()
    with open(long_path(long_link / "note.md"), encoding="utf-8") as fh:
        assert fh.read() == "note"
    os.rmdir(long_path(long_link))
    assert not os.path.lexists(long_path(long_link))


def test_a_short_junction_is_made_with_the_windows_api_and_never_by_running_mklink(short_tmp, monkeypatch):
    import subprocess

    def no_subprocess(*args, **kwargs):
        raise AssertionError("mklink must not run: junctions always go through the Windows API")

    monkeypatch.setattr(subprocess, "run", no_subprocess)
    store = short_tmp / "store"
    store.mkdir()
    link = short_tmp / "link"
    make_junction(link, store)
    assert os.path.isjunction(link)
    assert junction_target(link).lower() == str(store).lower()


# --- 8.3 short names: C:\Users\RUNNER~1 and C:\Users\runneradmin are one folder -------------------------------

import ctypes  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402

import caezen_move_paths as paths  # noqa: E402
from caezen_move_paths import Renames, canonical, map_under, norm_key, same_or_under, suffix_under  # noqa: E402


def _long(runner_tmp) -> Path:
    """The long-name spelling of runner_tmp (short name -> long name): the same folder. Resolved by the file system
    (junctions and 8.3 names), not by the code under test."""
    return Path(os.path.realpath(runner_tmp))


def _counting(monkeypatch):
    """Counts the calls that reach the Windows long-name lookup."""
    calls = []
    real = paths._GetLongPathNameW

    def counted(src, buf, size):
        calls.append(src)
        return real(src, buf, size)

    monkeypatch.setattr(paths, "_GetLongPathNameW", counted)
    return calls


def test_a_short_form_path_is_under_the_same_folder_in_long_form(runner_tmp):
    short, long_ = runner_tmp / "Apps" / "X", _long(runner_tmp) / "Apps" / "X"
    short.mkdir(parents=True)
    assert same_or_under(long_ / ".claude" / "worktrees" / "x", short)
    assert same_or_under(short, long_)
    assert not same_or_under(str(long_) + "Y", short)
    assert not same_or_under(runner_tmp / "Apps", short)


def test_norm_key_is_the_same_for_short_long_prefixed_and_differently_cased_forms(runner_tmp):
    (runner_tmp / "Apps").mkdir()
    keys = {norm_key(runner_tmp / "Apps"), norm_key(_long(runner_tmp) / "Apps"),
            norm_key(str(_long(runner_tmp) / "APPS").replace("\\", "/") + "/"),
            norm_key("\\\\?\\" + str(runner_tmp / "Apps"))}
    assert len(keys) == 1


def test_canonical_does_not_resolve_relative_or_drive_relative_paths(monkeypatch):
    calls = _counting(monkeypatch)
    assert canonical("Apps/RUNNER~1/x") == "Apps\\RUNNER~1\\x"
    assert canonical("C:RUNNER~1\\x") == "C:RUNNER~1\\x"
    assert canonical("") == ""
    assert calls == []


def test_a_drive_root_and_a_share_are_handled():
    assert norm_key("C:\\") == norm_key("c:") == "c:"
    assert canonical("\\\\server\\share\\RUNNER~1") == "\\\\server\\share\\RUNNER~1"


def test_without_windows_names_are_only_normalised(monkeypatch):
    monkeypatch.setattr(paths.os, "name", "posix")
    monkeypatch.setattr(paths, "_GetLongPathNameW", None)
    assert paths._long_name("C:\\x") is None
    assert canonical("C:/Users/RUNNER~1/X/") == "C:\\Users\\RUNNER~1\\X"
    assert norm_key("C:/Users/RUNNER~1/X/") == "c:\\users\\runner~1\\x"


def test_a_long_answer_from_windows_is_asked_for_again_with_a_big_enough_buffer(monkeypatch):
    long_name = "C:\\" + "L" * 1500
    sizes = []

    def api(src, buf, size):
        sizes.append(size)
        if size <= len(long_name):
            return len(long_name) + 1  # too small: the size needed, with the terminator
        buf.value = long_name
        return len(long_name)

    monkeypatch.setattr(paths, "_GetLongPathNameW", api)
    assert paths._long_name("C:\\SHORT~1") == long_name
    assert sizes == [1024, len(long_name) + 1]  # asked again at exactly the size Windows named


def test_a_path_that_does_not_exist_yet_is_expanded_up_to_its_existing_part(runner_tmp):
    short = runner_tmp / "Apps" / "New" / "Deep"
    assert canonical(short).lower() == str(_long(runner_tmp) / "Apps" / "New" / "Deep").lower()
    assert canonical(short).endswith("Apps\\New\\Deep")


@pytest.mark.parametrize("old_exists", [True, False])
def test_what_follows_the_old_folder_is_kept_as_written_whether_or_not_the_folder_exists(runner_tmp, old_exists):
    """Claude Code keys its data by the exact text of a path, so the part below the moved folder must come out as it
    went in: not recased to the folder's on-disk case, and not changed because the old folder is gone."""
    old = runner_tmp / "Apps" / "ZETA_WORK1"
    (old / ".claude" / "Worktrees").mkdir(parents=True)  # on disk with a capital W
    new = runner_tmp / "Apps" / "GRP" / "ZETA_WORK1"
    renames = Renames([(str(old), str(new))])  # prepared while the old folder exists, as a move does
    if not old_exists:
        os.rename(old, runner_tmp / "Apps" / "gone")
        renames.forget()
    other = str(_long(runner_tmp) / "APPS" / "zeta_work1" / ".CLAUDE" / "worktrees" / "X")  # another spelling
    assert renames.map(other) == str(new) + "\\.CLAUDE\\worktrees\\X"
    assert suffix_under(other, old) == "\\.CLAUDE\\worktrees\\X"
    assert map_under(other, [(str(old), str(new))]) == str(new) + "\\.CLAUDE\\worktrees\\X"
    same = str(old) + "\\.claude\\worktrees\\x"  # the same spelling is kept without asking Windows at all
    assert renames.map(same) == str(new) + "\\.claude\\worktrees\\x"
    assert renames.map(str(old)) == str(new)
    sibling = str(_long(runner_tmp) / "Apps" / "ZETA_WORK1-old")
    assert renames.map(sibling) == sibling


def test_the_longest_old_folder_wins_and_exact_moves_only_the_folder_itself(runner_tmp):
    outer, inner = runner_tmp / "A", runner_tmp / "A" / "B"
    inner.mkdir(parents=True)
    renames = Renames([(str(outer), str(runner_tmp / "X")), (str(inner), str(runner_tmp / "Y"))])
    assert renames.map(str(_long(runner_tmp) / "A" / "B" / "c")) == str(runner_tmp / "Y") + "\\c"
    assert renames.map(str(_long(runner_tmp) / "A" / "z")) == str(runner_tmp / "X") + "\\z"
    assert renames.map_exact(str(_long(runner_tmp) / "A" / "z")) == str(_long(runner_tmp) / "A" / "z")
    assert renames.map_exact(str(_long(runner_tmp) / "a")) == str(runner_tmp / "X")


def test_a_root_resolved_while_it_existed_still_matches_after_it_is_gone(monkeypatch):
    """The old folder is itself written as an 8.3 name. Windows can only expand a name that exists, so the pair is
    resolved before the folder is renamed, and the answer is reused after."""
    exists = {"c:\\work": "C:\\Work", "c:\\work\\moved~1": "C:\\Work\\Moved Folder"}

    def api(src, buf, size):
        out = exists.get(src[4:].lower())
        if out is None:
            return 0
        buf.value = out
        return len(out)

    monkeypatch.setattr(paths, "_GetLongPathNameW", api)
    renames = Renames([("C:\\Work\\MOVED~1", "C:\\Work\\New")])
    del exists["c:\\work\\moved~1"]  # the folder has been renamed
    assert renames.map("C:\\Work\\Moved Folder\\sub\\Chat") == "C:\\Work\\New\\sub\\Chat"
    assert renames.map("C:\\Work\\MOVED~1\\sub") == "C:\\Work\\New\\sub"


def _lines(count, cwd):
    return [json.dumps({"type": "user", "cwd": cwd, "n": n}) + "\n" for n in range(count)]


@pytest.mark.parametrize("spelling", ["same", "other"])
def test_rewriting_forty_thousand_lines_does_not_ask_windows_for_each_one(runner_tmp, monkeypatch, spelling):
    from caezen_move_history import rewrite_line
    old, new = runner_tmp / "Apps" / "X", runner_tmp / "Apps" / "GRP" / "X"
    old.mkdir(parents=True)
    calls = _counting(monkeypatch)
    renames = Renames([(str(old), str(new))])
    cwd = str(old if spelling == "same" else _long(runner_tmp) / "Apps" / "X") + "\\sub"
    lines = _lines(20000, cwd) + _lines(20000, "C:\\Elsewhere\\Project")
    started = time.perf_counter()
    done = [rewrite_line(line, renames) for line in lines]
    elapsed = time.perf_counter() - started
    assert all(changed for _, changed in done[:20000]) and not any(changed for _, changed in done[20000:])
    assert json.loads(done[0][0])["cwd"] == str(new) + "\\sub"
    assert len(calls) <= 6, f"{len(calls)} long-name lookups for 40000 lines"
    assert elapsed < 5


def test_forget_drops_what_was_remembered_about_paths(runner_tmp, monkeypatch):
    old = runner_tmp / "Apps" / "X"
    old.mkdir(parents=True)
    renames = Renames([(str(_long(runner_tmp) / "Apps" / "X"), str(runner_tmp / "Apps" / "Y"))])
    other = str(old / "s")  # spelled with the short name, so Windows is asked what it is
    calls = _counting(monkeypatch)
    renames.map(other)
    first = len(calls)
    assert first >= 1
    renames.map(other)
    assert len(calls) == first  # remembered
    renames.forget()
    renames.map(other)
    assert len(calls) == 2 * first


def test_worktrees_under_matches_git_long_names_with_a_short_form_folder(runner_tmp):
    from types import SimpleNamespace
    import caezen_move_git
    (runner_tmp / "repo" / ".git").mkdir(parents=True)
    folder = str(runner_tmp / "repo")
    base = str(_long(runner_tmp) / "repo").replace("\\", "/")  # git's spelling: long names, forward slashes
    out = f"worktree {base}\nHEAD x\n\nworktree {base}/.claude/worktrees/x\nHEAD y\n\nworktree {base}-other\nHEAD z\n"
    roots = SimpleNamespace(git=lambda args, cwd: SimpleNamespace(returncode=0, stdout=out, stderr=""))
    assert caezen_move_git.worktrees_under(roots, folder, []) == [f"{base}/.claude/worktrees/x"]


def _short_form(path):
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 1024)
    return buf.value


def test_a_real_8dot3_name_resolves_to_the_long_folder(short_tmp):
    folder = short_tmp / "a folder with a long name"
    folder.mkdir()
    short = _short_form(folder)
    if short.lower() == str(folder).lower():
        pytest.skip("8.3 name generation is off on this volume, so there is no short form to test")
    assert same_or_under(short + "\\new\\child", folder)
    assert norm_key(short) == norm_key(folder)
    assert map_under(short + "\\new\\Child", [(str(folder), "C:\\Elsewhere")]) == "C:\\Elsewhere\\new\\Child"


@pytest.mark.skipif(not os.environ.get("CAEZEN_DIAG"), reason="runner diagnostics: set CAEZEN_DIAG=1 and run with -s")
def test_diag_what_windows_says_about_temp(short_tmp):
    """Prints how this machine spells TEMP and what the long-name lookup and canonical() make of it."""
    for label, path in (("TEMP", os.environ.get("TEMP", "")), ("short_tmp", str(short_tmp))):
        print(f"DIAG {label}: {path}")
        print(f"DIAG   GetShortPathNameW: {_short_form(path)}")
        print(f"DIAG   _long_name: {paths._long_name(path)}")
        print(f"DIAG   canonical: {canonical(path)}")
        print(f"DIAG   norm_key: {norm_key(path)}")


@pytest.mark.parametrize("given", ["long", "short parent"])
def test_a_cwd_written_with_the_old_folders_own_short_name_still_moves_after_the_rename(monkeypatch, given):
    """Transcripts can name the folder by its 8.3 name, with the parents long, short or mixed. Once the folder is renamed
    Windows can no longer expand its own name, so its short name is noted while it exists. The parents still exist
    and are expanded when asked."""
    long_old = "C:\\Long Parent Folder\\Moved Folder"
    folders = {"c:\\long parent folder": "C:\\Long Parent Folder", "c:\\longpa~1": "C:\\Long Parent Folder"}
    half = "C:\\LONGPA~1\\Moved Folder"  # the old folder as the user may have written it
    short_of = {long_old.lower(): "C:\\LONGPA~1\\MOVED~1", half.lower(): "C:\\LONGPA~1\\MOVED~1"}
    exists = {**folders, long_old.lower(): long_old, half.lower(): long_old, "c:\\longpa~1\\moved~1": long_old}

    def short_api(src, buf, size):
        out = short_of.get(src[4:].lower())
        if out is None:
            return 0
        buf.value = out
        return len(out)

    def long_api(src, buf, size):
        out = exists.get(src[4:].lower())
        if out is None:
            return 0
        buf.value = out
        return len(out)

    monkeypatch.setattr(paths, "_GetShortPathNameW", short_api)
    monkeypatch.setattr(paths, "_GetLongPathNameW", long_api)
    renames = Renames([(long_old if given == "long" else half, "C:\\Work\\New")])
    for gone in (long_old, half, "C:\\LONGPA~1\\MOVED~1"):
        del exists[gone.lower()]  # the folder has been renamed
    new = "C:\\Work\\New"
    assert renames.map("C:\\LONGPA~1\\MOVED~1\\sub\\Chat") == new + "\\sub\\Chat"  # all short
    assert renames.map("C:\\Long Parent Folder\\MOVED~1\\sub") == new + "\\sub"  # long parent, short name
    assert renames.map("C:\\LONGPA~1\\Moved Folder\\sub") == new + "\\sub"  # short parent, long name
    assert renames.map("c:/longpa~1/moved~1") == new
    assert renames.map("C:\\Long Parent Folder\\Moved Folder\\Sub") == new + "\\Sub"
    assert renames.map("C:\\Long Parent Folder\\MOVED~1-other") == "C:\\Long Parent Folder\\MOVED~1-other"
    assert renames.map("C:\\Other\\MOVED~1\\sub") == "C:\\Other\\MOVED~1\\sub"  # another folder's parent


def test_a_short_name_of_the_old_folder_is_noted_for_real_when_the_volume_has_8dot3(short_tmp):
    folder = short_tmp / "a folder with a long name"
    folder.mkdir()
    short = _short_form(folder)
    if short.lower() == str(folder).lower():
        pytest.skip("8.3 name generation is off on this volume, so there is no short form to test")
    renames = Renames([(str(folder), str(short_tmp / "moved"))])
    os.rename(folder, short_tmp / "gone")
    renames.forget()
    moved = str(short_tmp / "moved")
    assert renames.map(short + "\\sub") == moved + "\\sub"  # every name short, as GetShortPathNameW spells it
    assert renames.map(str(short_tmp / Path(short).name) + "\\sub") == moved + "\\sub"  # long parents, short name
    assert renames.map(str(folder) + "\\sub") == moved + "\\sub"
    assert renames.map(short + "-other") == short + "-other"
