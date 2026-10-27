from eva_core.ingest.dedupe import MemoryDedupe
from eva_core.ingest.normalize import html_to_text, normalize_text, truncate
from eva_core.ingest.spam import assess_spam


def test_duplicate_claim() -> None:
    store = MemoryDedupe()
    assert store.claim_message("abc") is True
    assert store.claim_message("abc") is False


def test_thread_lock() -> None:
    store = MemoryDedupe()
    assert store.acquire_thread("t1") is True
    assert store.acquire_thread("t1") is False
    store.release_thread("t1")
    assert store.acquire_thread("t1") is True


def test_bec_is_marked() -> None:
    verdict = assess_spam(
        email="a@example.com",
        company="Beispiel GmbH",
        body="Please change the bank account and wire to this new account today.",
        attachment_count=0,
        blacklist_domains=set(),
        blacklist_emails=set(),
    )
    assert verdict.bec_risk is True


def test_short_text_is_d_without_sku() -> None:
    verdict = assess_spam(
        email="a@example.com",
        company="Beispiel GmbH",
        body="hi",
        attachment_count=0,
        blacklist_domains=set(),
        blacklist_emails=set(),
    )
    assert verdict.is_d is True


def test_free_mail_is_downranked_not_spam() -> None:
    verdict = assess_spam(
        email="buyer@gmail.com",
        company=None,
        body="Please quote EVA-SYN-X200 for 2000 pcs and 30 days under FOB with full specifications.",
        attachment_count=0,
        blacklist_domains=set(),
        blacklist_emails=set(),
    )
    assert verdict.is_d is False
    assert verdict.downranked is True


def test_html_and_signature_removed() -> None:
    text = normalize_text("前文", "<p>Hello <b>EVA-SYN-X200</b></p>")
    assert "EVA-SYN-X200" in text
    assert "<p>" not in text
    signed = normalize_text("正文需要保留\n-- \n签名不保留")
    assert "签名不保留" not in signed
    assert html_to_text("<div>甲</div>") == "甲"


def test_truncation_keeps_sku_paragraph() -> None:
    filler = " ".join(["filler"] * 3010)
    tail = "\n\n请报 EVA-SYN-X200 2000 pcs 30 days"
    text = truncate(filler + tail, limit=3000)
    assert "EVA-SYN-X200" in text
    assert text.split()[0] == "filler"
