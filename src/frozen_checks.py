"""Explicit diagnostics modes for the frozen build; never act on user music."""
import io
import sys
import unittest
from pathlib import Path
from music_core import ROOT, atomic_json


def run():
    if "--tag-self-test" in sys.argv:
        # Package and execute the real integration/rollback/resume test suite.
        import test_ui_ctrl034
        import test_app_updater
        import test_music_catalog
        import test_music_tags
        import test_service_manager
        import test_windows_session
        import test_windows_login_ui
        import test_release_notice
        import test_pipeline
        import test_windows_update
        from test_v030_workflows import LocalWorkflowTests
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(module)
                                   for module in (test_app_updater, test_windows_update, test_ui_ctrl034, test_music_catalog, test_music_tags, test_pipeline, test_service_manager,
                                                  test_windows_session, test_windows_login_ui, test_release_notice))
        for name in ("test_offline_gui_convert_cue_tags_library_release_check",
                     "test_explorer_drop",
                     "test_batch_embed_local_sidecars",
                     "test_separate_lyrics_directory",
                     "test_resolve_lrc_conflicts",
                     "test_automatic_completion_preserves_raw_tags_and_all_covers",
                     "test_automatic_completion_respects_wav_info_with_no_id3",
                     "test_edit_during_tag_read_is_preserved"):
            suite.addTest(LocalWorkflowTests(name))
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
        report = {"frozen": bool(getattr(sys, "frozen", False)), "root": str(ROOT),
                  "tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
                  "output": stream.getvalue(), "success": result.wasSuccessful()}
        atomic_json(Path(sys.argv[sys.argv.index("--tag-self-test") + 1]), report)
        if not result.wasSuccessful():
            raise RuntimeError(stream.getvalue())
    else:
        from music_matching import Matcher, lyric_text
        local = {"title": "Nuedori", "artist": "Suara",
                 "album": "Utawarerumono Itsuwarino Kamen and Futari No Hakuoro Kasyu", "duration": 300}
        match = Matcher(country="gb").match(local)
        meta, lyric = match.get("metadata") or {}, match.get("lyric") or {}
        text, kind = lyric_text(lyric)
        # Do not record the actual lyric text in diagnostic reports.
        report = {"frozen": bool(getattr(sys, "frozen", False)), "root": str(ROOT),
                  "metadata": {k: meta.get(k) for k in ("title", "artist", "score", "ready")},
                  "lyrics": {"kind": kind, "lines": len(text.splitlines()), "ready": lyric.get("ready")},
                  "errors": match.get("errors"), "success": bool(meta.get("ready") and text and lyric.get("ready"))}
        atomic_json(Path(sys.argv[sys.argv.index("--online-match-test") + 1]), report)
        if not report["success"]:
            raise RuntimeError("Online match diagnostic incomplete; see report")
