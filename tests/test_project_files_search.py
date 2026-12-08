"""What a search finds, in which order, and what it never returns."""

import logging
import threading
import time
from pathlib import Path

import pytest
from _project_files_support import (
    approved_grant,
    make_project,
    make_search,
    search_paths,
    write_text,
)
from _project_support import make_symlink

from jarvis.core.config import ProjectFilesSettings
from jarvis.journal.retrieval import Pymorphy3Normalizer
from jarvis.project_files import search as search_module
from jarvis.project_files.file_content import FileState
from jarvis.project_files.file_pieces import file_pieces
from jarvis.project_files.fingerprint import take_fingerprint
from jarvis.project_files.index_store import IndexShape, open_index
from jarvis.project_files.refresh import RefreshReport
from jarvis.project_files.search import (
    ProjectFileSearch,
    QueryHasNoWords,
)

STORAGE_SOURCE = """import storage


class StorageTest:
    def veryLongTest(self):
        return 1


def read_project_grant(project):
    return project.grant


def caller(storage):
    return storage.veryLongTest()
"""


@pytest.fixture(scope="module")
def morphology() -> Pymorphy3Normalizer:
    return Pymorphy3Normalizer()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return make_project(tmp_path)


def _hits(root: Path, query: str, *, limit: int = 10, search=None):
    search = search or make_search()
    return search.search(approved_grant(root), query, limit).hits


def _labels(root: Path, query: str, **options) -> list[str]:
    return [hit.label for hit in _hits(root, query, **options)]


# --- queries ------------------------------------------------------------------


def test_a_word_finds_a_symbol_whose_name_contains_it(root):
    write_text(root, "src/storage.py", STORAGE_SOURCE)

    assert _labels(root, "grant") == ["read_project_grant:9"]


def test_a_whole_symbol_name_finds_the_symbol(root):
    write_text(root, "src/storage.py", STORAGE_SOURCE)

    assert _labels(root, "read_project_grant")[0] == "read_project_grant:9"


def test_a_qualified_name_finds_its_symbol(root):
    write_text(root, "src/storage.py", STORAGE_SOURCE)

    assert _labels(root, "StorageTest.veryLongTest")[0] == "StorageTest.veryLongTest:5"


def test_a_camel_case_word_also_finds_a_piece_that_only_calls_the_identifier(root):
    write_text(root, "src/storage.py", STORAGE_SOURCE)

    assert _labels(root, "veryLongTest") == [
        "StorageTest.veryLongTest:5",
        "caller:13",
    ]


@pytest.mark.parametrize("query", ["read_check.py", "read check", "READ_CHECK"])
def test_a_file_is_found_by_its_file_name(root, query):
    write_text(root, "src/jarvis/project/read_check.py", "x = 1\n")
    write_text(root, "src/jarvis/project/other.py", "y = 2\n")

    assert [hit.path for hit in _hits(root, query)] == [
        "src/jarvis/project/read_check.py"
    ]


def test_a_markdown_file_is_found_by_its_name_in_any_case(root):
    write_text(root, "PROJECT.md", "# Title\nbody\n")
    write_text(root, "README.md", "# Other\nbody\n")

    assert {hit.path for hit in _hits(root, "PROJECT.md")} == {"PROJECT.md"}


def test_a_directory_path_finds_the_files_below_it(root):
    write_text(root, "src/jarvis/project/a.py", "a = 1\n")
    write_text(root, "src/jarvis/tools/b.py", "b = 1\n")

    assert [hit.path for hit in _hits(root, "src/jarvis/project")] == [
        "src/jarvis/project/a.py"
    ]


def test_a_russian_word_matches_its_other_forms(root, morphology):
    write_text(
        root,
        "notes.md",
        "# Заметки\nОн ходил по комнате\n",
    )
    search = ProjectFileSearch(ProjectFilesSettings(), morphology)

    assert [hit.path for hit in _hits(root, "ходить", search=search)] == ["notes.md"]


def test_a_mixed_russian_and_english_query_needs_both_words(root, morphology):
    write_text(
        root,
        "a.md",
        "функция читает read_project_grant\n",
    )
    write_text(
        root,
        "b.md",
        "функция читает файл\n",
    )
    search = ProjectFileSearch(ProjectFilesSettings(), morphology)

    assert [hit.path for hit in _hits(root, "читать grant", search=search)] == ["a.md"]


def test_every_word_of_a_query_must_match(root):
    write_text(root, "a.txt", "alpha beta\n")
    write_text(root, "b.txt", "alpha only\n")

    assert search_paths(make_search(), approved_grant(root), "alpha beta") == ["a.txt"]


@pytest.mark.parametrize(
    "query",
    [
        '"unbalanced',
        "a (b",
        "x -y",
        "star*",
        "NEAR(a b, 2)",
        "col:value",
        "^start",
        "a OR",
        "{a b}",
    ],
)
def test_query_syntax_never_reaches_fts5(root, query):
    write_text(root, "a.txt", "a b star x y col value start or near\n")

    make_search().search(approved_grant(root), query)


def test_the_word_or_in_a_query_is_a_word_and_not_an_operator(root):
    write_text(root, "both.txt", "first or second\n")
    write_text(root, "one.txt", "first\n")

    assert search_paths(make_search(), approved_grant(root), "first OR second") == [
        "both.txt"
    ]


def test_a_query_with_no_word_parts_is_refused(root):
    write_text(root, "a.txt", "alpha\n")

    with pytest.raises(QueryHasNoWords):
        make_search().search(approved_grant(root), '"*-() ._')


def test_a_line_number_of_a_label_is_not_matched_by_a_search_for_that_number(root):
    filler = "".join(f"line_{n} = 'x'\n" for n in range(1, 9))
    write_text(root, "a.py", filler + "def alpha():\n    return 'beta'\n")

    assert _hits(root, "alpha")[0].label == "alpha:9"
    assert _hits(root, "9") == ()


# --- order --------------------------------------------------------------------


def test_an_exact_name_comes_before_an_exact_last_name_before_everything_else(root):
    write_text(
        root,
        "a.py",
        "def mention():\n"
        + "    helper = helper = helper = helper = 1  # helper helper helper\n"
        + "\n\nclass Foo:\n    def helper(self):\n        pass\n"
        + "\n\ndef helper():\n    pass\n",
    )

    assert _labels(root, "helper") == ["helper:10", "Foo.helper:6", "mention:1"]


def test_an_exact_path_comes_before_an_exact_file_name(root):
    write_text(root, "docs/readme.md", "alpha\n")
    write_text(root, "readme.md", "alpha\n")

    assert [hit.path for hit in _hits(root, "readme.md")] == [
        "readme.md",
        "docs/readme.md",
    ]
    assert next(hit.path for hit in _hits(root, "docs/readme.md")) == "docs/readme.md"


def test_equal_scores_are_ordered_by_path_and_then_by_start_line(root):
    same = "".join(f"line {n}\n" for n in range(1, 7))
    write_text(root, "b.txt", same)
    write_text(root, "a.txt", same)
    settings = ProjectFilesSettings(max_piece_lines=3)

    hits = _hits(root, "line", search=make_search(settings))

    assert [(hit.path, hit.start_line) for hit in hits] == [
        ("a.txt", 1),
        ("a.txt", 4),
        ("b.txt", 1),
        ("b.txt", 4),
    ]


def test_the_limit_bounds_the_hits(root):
    write_text(root, "a.txt", "".join(f"word {n}\n" for n in range(30)))

    search = make_search(ProjectFilesSettings(max_piece_lines=1))

    assert len(_hits(root, "word", limit=3, search=search)) == 3


def test_a_hit_carries_path_lines_label_revision_and_a_short_snippet(root):
    write_text(root, "src/a.py", "def alpha():\n    return 'needle in a haystack'\n")

    hit = _hits(root, "needle")[0]

    assert (hit.path, hit.start_line, hit.end_line, hit.label) == (
        "src/a.py",
        1,
        2,
        "alpha:1",
    )
    assert len(hit.revision) == 16
    assert "needle" in hit.snippet
    assert len(hit.snippet) <= 240
    assert "\n" not in hit.snippet


# --- what a search never returns ----------------------------------------------


def _stale_entries_claimed_current(monkeypatch, root: Path) -> None:
    """The refresh keeps every row of the index and calls it current, as a
    stale index would."""

    def keep_everything(store, grant, shape, clock=None):
        stored = store.stored_files()
        return RefreshReport(
            current={path: file.fingerprint.revision for path, file in stored.items()}
        )

    monkeypatch.setattr(search_module, "refresh_index", keep_everything)


def _index_stale_entry(root: Path, relative: str, text: str = "alpha stale\n") -> None:
    shape = IndexShape(
        ProjectFilesSettings().max_piece_lines, ProjectFilesSettings().max_file_bytes
    )
    path = root / relative
    with open_index(root, shape) as store:
        store.replace_file(
            relative,
            take_fingerprint(path.resolve()),
            FileState.INDEXED,
            file_pieces(relative, text, 60),
        )


def test_a_stale_entry_outside_the_narrowed_grant_is_never_returned(root, monkeypatch):
    write_text(root, "docs/a.md", "alpha\n")
    write_text(root, "src/b.py", "alpha = 1\n")
    search = make_search()
    search.search(approved_grant(root), "alpha")
    _stale_entries_claimed_current(monkeypatch, root)

    hits = search.search(approved_grant(root, "docs/**"), "alpha").hits

    assert [hit.path for hit in hits] == ["docs/a.md"]


def test_a_stale_entry_of_an_always_denied_file_is_never_returned(root, monkeypatch):
    write_text(root, "a.txt", "alpha\n")
    write_text(root, ".env", "alpha=secret\n")
    _index_stale_entry(root, ".env", "alpha=secret\n")
    _stale_entries_claimed_current(monkeypatch, root)

    hits = make_search().search(approved_grant(root), "alpha").hits

    assert ".env" not in [hit.path for hit in hits]


def test_a_stale_entry_of_a_deleted_file_is_never_returned(root, monkeypatch):
    path = write_text(root, "gone.txt", "alpha\n")
    write_text(root, "a.txt", "alpha\n")
    _index_stale_entry(root, "gone.txt", "alpha\n")
    path.unlink()
    _stale_entries_claimed_current(monkeypatch, root)

    hits = make_search().search(approved_grant(root), "alpha").hits

    assert "gone.txt" not in [hit.path for hit in hits]


def test_a_stale_entry_whose_link_now_leaves_the_root_is_never_returned(
    root, tmp_path, monkeypatch
):
    outside = write_text(tmp_path / "outside", "secret.txt", "alpha outside\n")
    write_text(root, "a.txt", "alpha\n")
    stale = write_text(root, "stale.txt", "alpha\n")
    _index_stale_entry(root, "stale.txt", "alpha\n")
    stale.unlink()
    make_symlink(root / "stale.txt", outside)
    _stale_entries_claimed_current(monkeypatch, root)

    hits = make_search().search(approved_grant(root), "alpha").hits

    assert "stale.txt" not in [hit.path for hit in hits]


def test_refused_candidates_do_not_use_up_the_limit(root, monkeypatch):
    for name in ("a", "b", "c", "d"):
        write_text(root, f"{name}.txt", "alpha\n")
    search = make_search()
    search.search(approved_grant(root), "alpha")
    real_may_read = search_module.may_read

    def allow_only_c_and_d(grant, path):
        return real_may_read(approved_grant(root, "c.txt", "d.txt"), path)

    monkeypatch.setattr(search_module, "may_read", allow_only_c_and_d)

    hits = search.search(approved_grant(root), "alpha", limit=2).hits

    assert [hit.path for hit in hits] == ["c.txt", "d.txt"]


# --- log ----------------------------------------------------------------------


def test_one_info_line_per_search_names_counts_and_timings_but_no_text(root, caplog):
    write_text(root, "a.txt", "needle in the secret haystack\n")
    caplog.set_level(logging.INFO, logger=search_module.logger.name)

    make_search().search(approved_grant(root), "needle")

    records = [r for r in caplog.records if r.name == search_module.logger.name]
    assert len(records) == 1
    message = records[0].getMessage()
    assert records[0].levelno == logging.INFO
    for expected in ("query_chars=6", "hits=1", "checked=1", "indexed=1", "walk_ms="):
        assert expected in message
    assert "needle" not in message
    assert "secret" not in message


def test_two_searches_at_once_run_one_after_the_other(root, monkeypatch):
    write_text(root, "a.txt", "alpha\n")
    running = []
    overlaps = []
    real_refresh = search_module.refresh_index

    def slow_refresh(*arguments, **keywords):
        running.append(1)
        overlaps.append(len(running))
        time.sleep(0.05)
        running.pop()
        return real_refresh(*arguments, **keywords)

    monkeypatch.setattr(search_module, "refresh_index", slow_refresh)
    search = make_search()
    grant = approved_grant(root)
    threads = [
        threading.Thread(target=search.search, args=(grant, "alpha")) for _ in range(3)
    ]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert overlaps == [1, 1, 1]


# --- combining marks and the FTS5 tokenizer -------------------------------------

DECOMPOSED_YOLKA = "\u0435\u0308\u043b\u043a\u0430"
PRECOMPOSED_YOLKA = "\u0451\u043b\u043a\u0430"
PLAIN_ELKA = "\u0435\u043b\u043a\u0430"
DECOMPOSED_ECLAIR = "e\u0301clair"


@pytest.mark.parametrize(
    "word", [DECOMPOSED_YOLKA, DECOMPOSED_ECLAIR], ids=["cyrillic", "latin"]
)
def test_a_word_with_a_combining_mark_is_one_word_in_the_file_and_in_the_query(
    root, word
):
    write_text(root, "a.txt", f"before {word} after\n")
    write_text(root, "b.txt", "unrelated\n")

    assert _hits_of_paths(root, word) == ["a.txt"]


def test_a_decomposed_word_matches_the_same_word_without_the_mark(root):
    write_text(root, "a.txt", "an eclair here\n")

    assert _hits_of_paths(root, DECOMPOSED_ECLAIR) == ["a.txt"]


def test_a_precomposed_yo_in_the_file_is_found_by_the_precomposed_query(
    root, morphology
):
    write_text(root, "a.txt", f"{PRECOMPOSED_YOLKA} stoit\n")
    search = ProjectFileSearch(ProjectFilesSettings(), morphology)

    assert _hits_of_paths(root, PRECOMPOSED_YOLKA, search=search) == ["a.txt"]


def test_a_plain_e_query_finds_a_precomposed_yo_through_the_morphology_forms(
    root, morphology
):
    write_text(root, "a.txt", f"{PRECOMPOSED_YOLKA} stoit\n")
    search = ProjectFileSearch(ProjectFilesSettings(), morphology)

    assert _hits_of_paths(root, PLAIN_ELKA, search=search) == ["a.txt"]


def test_fts5_alone_does_not_fold_a_precomposed_yo_into_e(root):
    write_text(root, "a.txt", f"{PRECOMPOSED_YOLKA} stoit\n")

    assert _hits_of_paths(root, PLAIN_ELKA) == []


def _hits_of_paths(root: Path, query: str, *, search=None) -> list[str]:
    return [hit.path for hit in _hits(root, query, search=search)]


def test_a_file_that_starts_with_many_blank_lines_still_yields_its_definition(root):
    write_text(root, "f.py", "\n" * 600 + "def f():\n    return 1\n")

    hits = _hits(root, "f")

    assert [(hit.label, hit.snippet) for hit in hits] == [
        ("f:601", "def f(): return 1")
    ]


# --- canonically equivalent forms ------------------------------------------------


def test_a_decomposed_word_in_a_file_is_found_by_the_precomposed_query(root):
    write_text(root, "a.txt", f"{DECOMPOSED_YOLKA} stoit\n")
    search = make_search()

    assert _hits_of_paths(root, PRECOMPOSED_YOLKA, search=search) == ["a.txt"]


def test_a_precomposed_word_in_a_file_is_found_by_the_decomposed_query(root):
    write_text(root, "a.txt", f"{PRECOMPOSED_YOLKA} stoit\n")

    assert _hits_of_paths(root, DECOMPOSED_YOLKA) == ["a.txt"]


def test_a_decomposed_file_name_is_found_by_the_precomposed_query(root):
    write_text(root, f"{DECOMPOSED_YOLKA}.txt", "text\n")

    hits = _hits(root, PRECOMPOSED_YOLKA)

    assert [hit.path for hit in hits] == [f"{DECOMPOSED_YOLKA}.txt"]


def test_an_exact_decomposed_file_name_ranks_as_an_exact_name_for_a_precomposed_query(
    root,
):
    write_text(root, f"{DECOMPOSED_YOLKA}.txt", f"{PRECOMPOSED_YOLKA}\n")
    write_text(root, "other.txt", f"{PRECOMPOSED_YOLKA} " * 20 + "\n")

    hits = _hits(root, f"{PRECOMPOSED_YOLKA}.txt")

    assert hits[0].path == f"{DECOMPOSED_YOLKA}.txt"
