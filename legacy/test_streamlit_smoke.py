"""Smoke test: execute every view of app.py against a stub Streamlit/Plotly (no browser needed).

It catches runtime errors in the UI code paths (wrong column names, bad data shapes); it does not check layout.
"""
import runpy
import sys
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app.py"


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __getattr__(self, name):
        return getattr(_ST, name)


class _Rerun(Exception):
    pass


class _ColumnConfig:
    def __getattr__(self, name):
        return lambda *a, **k: None


class _Fig:
    def __getattr__(self, name):
        return lambda *a, **k: self


class FakeST(types.ModuleType):
    def __init__(self):
        super().__init__("streamlit")
        self.choices = {}
        self.calls = []
        self.session_state = {}
        self.sidebar = _Ctx()
        self.column_config = _ColumnConfig()

    def cache_resource(self, *a, **k):
        return (lambda f: f) if not a or not callable(a[0]) else a[0]

    cache_data = cache_resource

    def radio(self, label, options, **k):
        return self.choices.get(label, options[0])

    def selectbox(self, label, options, index=0, **k):
        options = list(options)
        return self.choices.get(label, options[index] if options else None)

    def multiselect(self, label, options, default=None, **k):
        return self.choices.get(label, default if default is not None else [])

    def slider(self, label, a, b, value=None, **k):
        return value

    def select_slider(self, label, options, value=None, **k):
        return self.choices.get(label, value if value is not None else list(options)[0])

    def form(self, *a, **k):
        return _Ctx()

    def form_submit_button(self, label, *a, **k):
        return self.choices.get(label, False)

    def rerun(self):
        raise _Rerun()

    def text_area(self, label, value="", **k):
        return value

    def text_input(self, label, value="", **k):
        return value

    def file_uploader(self, *a, **k):
        return None

    def button(self, label, *a, **k):
        return self.choices.get(label, False)

    def columns(self, spec, **k):
        n = spec if isinstance(spec, int) else len(spec)
        return [_Ctx() for _ in range(n)]

    def tabs(self, labels):
        return [_Ctx() for _ in labels]

    def expander(self, *a, **k):
        return _Ctx()

    def container(self, *a, **k):
        return _Ctx()

    def dataframe(self, data, *a, **k):
        self.calls.append(("dataframe", getattr(data, "shape", None)))

    def __getattr__(self, name):  # title, header, metric, caption, plotly_chart, json, ...
        def f(*a, **k):
            self.calls.append((name, a[:1]))
        return f


_ST = None


def _install():
    global _ST
    _ST = FakeST()
    sys.modules["streamlit"] = _ST
    plotly = types.ModuleType("plotly")
    px = types.ModuleType("plotly.express")
    go = types.ModuleType("plotly.graph_objects")
    for fn in ("bar", "imshow", "line", "scatter"):
        setattr(px, fn, lambda *a, **k: _Fig())
    go.Figure = lambda *a, **k: _Fig()
    plotly.express, plotly.graph_objects = px, go
    sys.modules.update({"plotly": plotly, "plotly.express": px, "plotly.graph_objects": go})
    return _ST


MODES = ["🎓 Student", "🏭 Industry roles & ontology", "🏫 Department analytics",
         "📊 Evaluation (measurable evidence)", "📘 Method, assumptions & limits"]


@pytest.mark.parametrize("mode", MODES)
def test_view_runs(mode):
    st = _install()
    st.choices["View"] = mode
    runpy.run_path(str(APP), run_name="__main__")
    assert any(c[0] in ("title", "markdown") for c in st.calls)
    if mode == "🎓 Student":
        assert sum(1 for c in st.calls if c[0] == "plotly_chart") >= 3


def test_prove_it_quiz_and_journey(tmp_path, monkeypatch):
    """Render an open quiz, submit it, and render the readiness journey from a saved check log."""
    import skillgap.progress as progress
    monkeypatch.setattr(progress, "PROGRESS_DIR", tmp_path)
    st = _install()
    st.choices["View"] = "🎓 Student"
    from skillgap.pipeline import load_world
    rec = load_world().students[3]                      # the default persona in the app
    from skillgap.assess import QuestionBank
    bank = QuestionBank()
    sid = "python"
    st.session_state["quiz"] = {"student": rec["student_id"], "skill": sid, "seed": 42}
    st.choices["Submit answers"] = True
    with pytest.raises(_Rerun):                          # submit -> grade -> save -> rerun
        runpy.run_path(str(APP), run_name="__main__")
    log = progress.load_log(rec["student_id"])
    assert len(log) == 1 and log[0]["skill_id"] == sid
    # second run: no quiz open, journey chart + passport rendered from the log
    st2 = _install()
    st2.choices["View"] = "🎓 Student"
    runpy.run_path(str(APP), run_name="__main__")
    assert any(c[0] == "download_button" for c in st2.calls)


def test_paste_a_job_and_course_whatif():
    st = _install()
    st.choices["View"] = "🎓 Student"
    st.choices["Compare me against…"] = "A specific job posting I paste"
    runpy.run_path(str(APP), run_name="__main__")
    assert sum(1 for c in st.calls if c[0] == "plotly_chart") >= 3
    st = _install()
    st.choices["View"] = "🏫 Department analytics"
    runpy.run_path(str(APP), run_name="__main__")
    assert any(c[0] == "metric" and "Mean readiness" in str(c[1]) for c in st.calls)
