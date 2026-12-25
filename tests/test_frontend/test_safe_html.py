"""What a model writes is shown with an allow-list: nothing in it can fetch an address."""
from tests.test_frontend.test_untrusted_text import APP_JS


def test_answers_and_summaries_go_through_one_allow_list() -> None:
    script = APP_JS.read_text(encoding="utf-8")
    cleaner = script.split("function safeHtml")[1].split("\nfunction ")[0]
    allowed = cleaner.split("ALLOWED_TAGS:")[1].split("]")[0]

    assert script.count("DOMPurify.sanitize(") == 1
    for tag in ('"img"', '"video"', '"audio"', '"a"', '"style"', '"iframe"', '"source"', '"svg"'):
        assert tag not in allowed
    for attribute in ('"style"', '"src"', '"href"', '"poster"', '"srcset"'):
        assert attribute not in cleaner.split("ALLOWED_ATTR:")[1].split("]")[0]
