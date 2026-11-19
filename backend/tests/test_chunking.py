from app.services.chunking import chunk_pages, looks_like_heading


def test_heading_detection():
    assert looks_like_heading("Chapter 3: Memory")
    assert looks_like_heading("2.1 Indexing basics")
    assert looks_like_heading("INTRODUCTION")
    assert not looks_like_heading("This is a normal sentence that ends with a period.")


def test_chunks_follow_sections_and_pages():
    para = "word " * 120
    pages = [
        (1, f"INTRODUCTION\n{para}\n{para}"),
        (2, f"METHODS\n{para}"),
    ]
    chunks = chunk_pages(pages, size=500, overlap=50)
    assert chunks, "expected at least one chunk"
    assert chunks[0].section == "INTRODUCTION" and chunks[0].page == 1
    assert any(c.section == "METHODS" and c.page == 2 for c in chunks)
    # a chunk never mixes two sections
    assert all(not ("METHODS" in c.content and c.section == "INTRODUCTION") for c in chunks)
