from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_streamlit_app_renders_liquidityiq_demo_without_extraction():
    app = AppTest.from_file(
        Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"
    )

    app.run(timeout=30)

    assert len(app.exception) == 0
    assert app.title[0].value == "LiquidityIQ"
    assert "Executive Overview" in [subheader.value for subheader in app.subheader]
    assert "Execution Cost Lab" in [subheader.value for subheader in app.subheader]
    assert "Evidence" in [subheader.value for subheader in app.subheader]
    assert "Data Mode" in [header.value for header in app.header]


def test_synthetic_and_thin_local(tmp_path):
    import pandas as pd
    from itch_data_pipeline.analytics import liquidityiq as lib

    app = AppTest.from_file(
        Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py",
        default_timeout=45,
    )
    app.run()
    assert any("7,500 unpriced" in x.value for x in app.markdown)
    app.radio[0].set_value("25,000").run()
    assert any("of 25,000 shares" in x.value and ">2,500<" in x.value for x in app.markdown)
    app.sidebar.selectbox[0].select("local_artifacts").run()
    q = next(
        x
        for x in lib.load_liquidityiq_demo()["execution_snapshots"]
        if x["symbol"] == "QQQ"
    )
    path = lib.lob_snapshots_parquet_path(tmp_path, "2019-12-30", "QQQ")
    path.parent.mkdir(parents=True)
    pd.DataFrame(
        [
            dict(q, snapshot_number=1, sequence_number=1),
            dict(
                q,
                snapshot_number=2,
                sequence_number=2,
                ask_price_5_raw=None,
                ask_size_5=None,
            ),
        ]
    ).to_parquet(path)
    app.sidebar.text_input[0].set_value(str(tmp_path)).run()
    app.radio[0].set_value("50,000").run()
    assert not app.exception
    assert any("18,000 unpriced" in x.value for x in app.markdown)
    assert any("Unchecked" in x.value for x in app.caption)
    assert any("events unavailable" in x.value for x in app.info)
