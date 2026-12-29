"""Check what the bundled PPTX inspection script reports about a deck's slides."""

import importlib.util
import sys
import types
import zipfile
from pathlib import Path
from xml.etree import ElementTree

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "plugins/pptx-deck-creation/skills/pptx-reference-deck-analysis/scripts/inspect.py"
)
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"


def test_hidden_slides_are_reported(tmp_path, monkeypatch):
    # defusedxml is not a dev dependency, and this test writes its own XML.
    stub = types.SimpleNamespace(ElementTree=ElementTree)
    monkeypatch.setitem(sys.modules, "defusedxml", stub)
    spec = importlib.util.spec_from_file_location("pptx_inspect", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # PowerPoint stores the flag on the slide itself, as an xsd:boolean that defaults to true.
    slides = ["", ' show="1"', ' show="0"', ' show="false"']
    ids = "".join(f'<p:sldId id="{256 + n}" r:id="rId{n}"/>' for n in range(len(slides)))
    rels = "".join(
        f'<Relationship Id="rId{n}" Type="{R}/slide" Target="slides/slide{n}.xml"/>'
        for n in range(len(slides))
    )
    deck = tmp_path / "deck.pptx"
    with zipfile.ZipFile(deck, "w") as archive:
        archive.writestr(
            "ppt/presentation.xml",
            f'<p:presentation xmlns:p="{P}" xmlns:r="{R}"><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>',
        )
        archive.writestr(
            "ppt/_rels/presentation.xml.rels",
            f'<Relationships xmlns="{PR}">{rels}</Relationships>',
        )
        for n, show in enumerate(slides):
            archive.writestr(
                f"ppt/slides/slide{n}.xml",
                f'<p:sld xmlns:p="{P}"{show}><p:cSld><p:spTree/></p:cSld></p:sld>',
            )

    report = module.inspect(str(deck))
    assert [slide["hidden"] for slide in report["slides"]] == [False, False, True, True]
