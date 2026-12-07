from io import BytesIO
from pathlib import Path
import shutil
from unittest.mock import Mock

from PIL import Image, ImageChops, ImageDraw, ImageFont
import pytest

from lib.clankerguy_addons.manager import AddonManager


ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "addons" / "shirt-maker.addon"


@pytest.fixture
def shirt_bot(tmp_path):
    addon = tmp_path / "addons" / "shirt-maker.addon"
    shutil.copytree(ADDON, addon)
    replies = []
    images = []

    def reply(message, path=None):
        replies.append(message)
        if path:
            images.append(Path(path).read_bytes())

    manager = AddonManager(
        addons_dir=str(addon.parent), command_prefix="!", admin_ids=[],
        send_reply=reply, execute_command=Mock(), save_content=Mock(),
        update_profile=Mock(), push_raw=Mock(), role_checker=Mock(), pull_raw=Mock(),
    )
    manager.load_all()
    assert all(status.loaded for status in manager.get_status())
    return manager, replies, images, addon


def send(manager, arguments):
    assert manager.handle_message(text=f"!shirt {arguments}", sender="Member", user_id="1", data={})


@pytest.mark.parametrize("arguments, expected_lines", [
    ("hello -k", 1),
    ("hello world -k second line -r", 2),
    ("one -k two -r three -k", 3),
])
def test_sends_centered_colored_shirt(shirt_bot, arguments, expected_lines):
    manager, replies, images, addon = shirt_bot
    send(manager, arguments)
    assert replies == ["Shirt Maker"]
    assert len(images) == 1
    with Image.open(BytesIO(images[0])) as output, Image.open(addon / "base.png") as base:
        assert output.size == base.size
        difference = ImageChops.difference(output.convert("RGB"), base.convert("RGB"))
        box = difference.getbbox()
        assert box is not None
        assert 120 <= box[0] < box[2] <= 336
        assert 100 <= box[1] < box[3] <= 260
        colors = {color for _, color in output.convert("RGB").getcolors(output.width * output.height)}
        assert (0, 0, 0) in colors
        assert ((255, 0, 0) in colors) == ("-r" in arguments)
        rows = [y for y in range(output.height) if difference.crop((0, y, output.width, y + 1)).getbbox()]
        groups = 1 + sum(b - a > 1 for a, b in zip(rows, rows[1:]))
        assert groups == expected_lines
    assert not list((addon.parents[1] / "storage" / "shirt-maker").glob("*.png"))


@pytest.mark.parametrize("flag, color", [("-k", (0, 0, 0)), ("-r", (255, 0, 0))])
def test_text_is_bolder_than_regular_font(shirt_bot, flag, color):
    manager, _, images, addon = shirt_bot
    send(manager, f"HELLO {flag}")
    with Image.open(addon / "base.png") as base:
        regular = base.convert("RGB")
    font = ImageFont.load_default(size=round(regular.height * 0.07))
    ImageDraw.Draw(regular).text(
        (regular.width / 2, regular.height * 0.39), "HELLO",
        font=font, fill=color, anchor="mm",
    )
    with Image.open(BytesIO(images[0])) as output:
        rendered_colors = dict((pixel, count) for count, pixel in output.getcolors(output.width * output.height))
    regular_colors = dict((pixel, count) for count, pixel in regular.getcolors(regular.width * regular.height))
    assert rendered_colors.get(color, 0) > regular_colors.get(color, 0)


def test_ordinary_text_uses_bold_lexend(shirt_bot, monkeypatch):
    manager, replies, _, addon = shirt_bot
    drawn_fonts = []
    original = ImageDraw.ImageDraw.text

    def capture(draw, xy, text, *args, **kwargs):
        if text == "HELLO":
            drawn_fonts.append(kwargs["font"])
        return original(draw, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", capture)
    send(manager, "HELLO -k")
    assert replies == ["Shirt Maker"]
    expected = ImageFont.truetype(addon / "fonts" / "Lexend-VariableFont_wght.ttf", 109)
    regular_width = expected.getlength("HELLO")
    expected.set_variation_by_name("Bold")
    assert len(drawn_fonts) == 1
    assert drawn_fonts[0].getname()[0] == expected.getname()[0]
    assert drawn_fonts[0].getlength("HELLO") == expected.getlength("HELLO")
    assert drawn_fonts[0].getlength("HELLO") != regular_width


@pytest.mark.parametrize("text", ["𝑨𝒜𝙗", "A\u0332B", "漢字", "العربية", "مرحبا بالعالم"])
def test_unicode_text_renders_without_missing_glyphs(shirt_bot, text):
    manager, replies, images, addon = shirt_bot
    send(manager, f"{text} -k")
    assert replies == ["Shirt Maker"]
    with Image.open(BytesIO(images[0])) as output, Image.open(addon / "base.png") as base:
        assert ImageChops.difference(output.convert("RGB"), base.convert("RGB")).getbbox()


@pytest.mark.parametrize("emoji", ["😀", "👍🏽", "👨‍👩‍👧‍👦", "🇺🇸", "1️⃣"])
def test_color_emoji_and_unicode_can_be_mixed(shirt_bot, emoji):
    manager, replies, images, _ = shirt_bot
    send(manager, f"Hello 𝒜 {emoji} -k")
    assert replies == ["Shirt Maker"]
    with Image.open(BytesIO(images[0])) as image:
        colors = image.convert("RGB").getcolors(image.width * image.height)
        if emoji == "😀":
            assert any(max(rgb) - min(rgb) > 40 and count > 1 for count, rgb in colors)


def test_styled_letters_render_as_different_glyphs(shirt_bot):
    manager, replies, images, _ = shirt_bot
    send(manager, "𝑨 -k")
    send(manager, "𝒜 -k")
    assert replies == ["Shirt Maker", "Shirt Maker"]
    with Image.open(BytesIO(images[0])) as first, Image.open(BytesIO(images[1])) as second:
        assert ImageChops.difference(first, second).getbbox()


def test_combining_underline_is_visible(shirt_bot):
    manager, replies, images, _ = shirt_bot
    send(manager, "A -k")
    send(manager, "A\u0332 -k")
    assert replies == ["Shirt Maker", "Shirt Maker"]
    with Image.open(BytesIO(images[0])) as first, Image.open(BytesIO(images[1])) as second:
        assert ImageChops.difference(first, second).getbbox()


def test_unsupported_emoji_sequence_is_reported(shirt_bot):
    manager, replies, images, _ = shirt_bot
    send(manager, "😀‍🚀 -k")
    assert "cannot render this emoji sequence" in replies[-1]
    assert not images


def test_unsupported_character_is_reported(shirt_bot):
    manager, replies, images, _ = shirt_bot
    send(manager, "hello \U0010ffff -k")
    assert "cannot render" in replies[-1]
    assert not images


def test_rtl_with_mixed_fonts_is_reported(shirt_bot):
    manager, replies, images, _ = shirt_bot
    send(manager, "العربية 😀 -k")
    assert "right-to-left" in replies[-1]
    assert not images


@pytest.mark.parametrize("arguments", [
    "", "hello", "-k", "hello -k -r", "hello -k leftover",
    "one -k two -r three -k four -r",
])
def test_invalid_arguments_get_usage(shirt_bot, arguments):
    manager, replies, images, _ = shirt_bot
    send(manager, arguments)
    assert len(replies) == 1
    assert "Use !shirt" in replies[0]
    assert not images


def test_missing_template_is_reported(shirt_bot):
    manager, replies, images, addon = shirt_bot
    (addon / "base.png").unlink()
    send(manager, "hello -k")
    assert replies == ["Shirt Maker is missing its base.png template."]
    assert not images


def test_text_that_cannot_fit_is_reported(shirt_bot):
    manager, replies, images, _ = shirt_bot
    send(manager, f"{'W' * 200} -k")
    assert replies == ["The text is too long to fit on the shirt."]
    assert not images


def test_failed_upload_is_reported_and_temporary_image_removed(shirt_bot):
    manager, replies, _, addon = shirt_bot

    def fail_upload(message, path=None):
        if path:
            raise RuntimeError("upload failed")
        replies.append(message)

    manager._send_reply = fail_upload
    send(manager, "hello -k")
    assert any("upload failed" in message for message in replies)
    assert not list((addon.parents[1] / "storage" / "shirt-maker").glob("*.png"))
