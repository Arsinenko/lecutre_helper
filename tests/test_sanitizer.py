"""nh3 sanitizer policy tests (Phase 3): strict allowlist for LLM HTML."""

from lecture_helper.adapters.rendering.sanitizer import Nh3HTMLSanitizer


def sanitize(html: str) -> str:
    return Nh3HTMLSanitizer().sanitize(html)


def test_semantic_tags_and_directive_classes_survive() -> None:
    cleaned = sanitize(
        "<div class='callout key' id='c1'><p>Text <strong>bold</strong></p>"
        "<ul><li>item</li></ul></div>"
    )
    assert "<div" in cleaned
    assert "callout key" in cleaned
    assert "c1" in cleaned
    assert "<p>" in cleaned
    assert "<strong>" in cleaned
    assert "<li>item</li>" in cleaned


def test_svg_keeps_geometry_and_drops_onload() -> None:
    cleaned = sanitize(
        "<svg viewBox='0 0 100 100' onload='alert(1)'>"
        "<path d='M0 0 L100 100' stroke='red' onclick='alert(2)'></path>"
        "<circle cx='50' cy='50' r='20'></circle>"
        "<rect x='1' y='2' width='3' height='4'></rect>"
        "<line x1='0' y1='0' x2='10' y2='10'></line>"
        "<text x='5' y='5'>label</text>"
        "</svg>"
    )
    # Geometry survives...
    assert "viewBox" in cleaned
    assert "0 0 100 100" in cleaned
    assert "M0 0 L100 100" in cleaned
    assert "cx" in cleaned and "cy" in cleaned
    assert "x1" in cleaned and "y2" in cleaned
    assert "label" in cleaned
    # ...while every event handler is gone.
    assert "onload" not in cleaned
    assert "onclick" not in cleaned
    assert "alert" not in cleaned


def test_gradient_and_marker_camelcase_attributes_survive() -> None:
    cleaned = sanitize(
        "<svg><defs><linearGradient id='g' gradientUnits='userSpaceOnUse'>"
        "<stop offset='0' stop-color='red'></stop></linearGradient>"
        "<marker markerWidth='4' markerHeight='4' refX='2' refY='2' orient='auto'></marker>"
        "</defs></svg>"
    )
    assert "linearGradient" in cleaned
    assert "gradientUnits" in cleaned
    assert "userSpaceOnUse" in cleaned
    assert "stop-color" in cleaned
    assert "markerWidth" in cleaned
    assert "refX" in cleaned
    assert "orient" in cleaned


def test_data_translation_attributes_preserved() -> None:
    cleaned = sanitize(
        "<p data-trans-en='hello' data-trans-es='hola' "
        "data-lang-primary='en' data-lang-secondary='es'>text</p>"
    )
    assert "data-trans-en" in cleaned
    assert "hello" in cleaned
    assert "data-trans-es" in cleaned
    assert "hola" in cleaned
    assert "data-lang-primary" in cleaned
    assert "data-lang-secondary" in cleaned


def test_javascript_urls_are_killed_but_safe_and_relative_survive() -> None:
    killed = sanitize("<a href='javascript:alert(1)'>js</a>")
    assert "javascript" not in killed
    assert "alert" not in killed
    assert "<a" in killed  # the tag itself survives, only the URL is dropped

    tricky = sanitize("<a href='JaVaScRiPt:alert(1)'>js</a>")
    assert "alert" not in tricky

    assert "https://ok.example" in sanitize("<a href='https://ok.example'>ok</a>")
    assert "mailto:a@b.c" in sanitize("<a href='mailto:a@b.c'>mail</a>")
    # Relative URLs are required by the TOC anchors.
    assert "#toc" in sanitize("<a href='#toc'>rel</a>")


def test_script_style_iframe_and_img_are_removed() -> None:
    cleaned = sanitize(
        "<script>alert(1)</script>"
        "<style>body{color:red}</style>"
        "<iframe src='http://evil.example'></iframe>"
        "<img src='http://evil.example/x.png' alt='pic'>"
        "<p>keep</p>"
    )
    assert "script" not in cleaned
    assert "style" not in cleaned
    assert "iframe" not in cleaned
    assert "img" not in cleaned
    assert "evil.example" not in cleaned
    assert "keep" in cleaned


def test_style_attribute_and_src_are_removed() -> None:
    cleaned = sanitize("<p style='background:url(http://evil.example)'>safe text</p>")
    assert "style" not in cleaned
    assert "evil.example" not in cleaned
    assert "safe text" in cleaned
    # ``src`` is never allowlisted, even on otherwise-allowed tags.
    with_src = sanitize("<div src='http://evil.example'>x</div>")
    assert "src" not in with_src
    assert "evil.example" not in with_src


def test_xlink_href_javascript_is_killed() -> None:
    cleaned = sanitize("<svg><a xlink:href='javascript:alert(1)'>x</a></svg>")
    assert "javascript" not in cleaned
    assert "alert" not in cleaned


def test_table_semantics_preserved() -> None:
    cleaned = sanitize(
        "<table><thead><tr><th colspan='2' scope='col'>H</th></tr></thead>"
        "<tbody><tr><td>1</td></tr></tbody></table>"
    )
    assert "<table>" in cleaned
    assert "<thead>" in cleaned
    assert "colspan" in cleaned
    assert "scope" in cleaned


def test_caption_contract_figcaption_survives() -> None:
    cleaned = sanitize(
        "<figure class='figure figure--diagram'>"
        "<svg viewBox='0 0 10 10'></svg>"
        "<figcaption>Supply curve</figcaption></figure>"
    )
    assert "<figure" in cleaned
    assert "figure--diagram" in cleaned
    assert "<figcaption>" in cleaned
    assert "Supply curve" in cleaned


def test_sanitizer_is_idempotent() -> None:
    html = "<div class='callout warn' data-trans-en='hi'><p onclick='x()'>text</p></div>"
    once = sanitize(html)
    assert sanitize(once) == once
