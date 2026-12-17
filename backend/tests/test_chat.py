"""Retrieval, offline chat answers, flashcards and note models. No network needed."""
from app.config import get_settings
from app.schemas import NoteSection, NotesUpdate
from app.services.chat import ChatAnswer, _normalise_history, answer_question, offline_answer
from app.services.extraction import extract_pdf
from app.services.flashcards import cloze_cards, make_flashcards
from app.services.retrieval import Index, build_chunks, stem, tokenize

PAGES = [
    "Photosynthesis is the process by which green plants convert light energy into chemical energy. "
    "Chlorophyll in the chloroplasts absorbs sunlight, mostly in the blue and red wavelengths. "
    "The light reactions produce ATP and NADPH, which power the next stage of photosynthesis.",
    "The Calvin cycle uses ATP and NADPH to fix carbon dioxide into glucose. "
    "Rubisco is the enzyme that captures carbon dioxide during the Calvin cycle. "
    "Glucose produced by photosynthesis is used for growth or stored as starch in the plant.",
    "",
    "Environmental factors such as light intensity, temperature and carbon dioxide concentration "
    "affect the rate of photosynthesis. Plants in dry climates close their stomata to save water, "
    "which limits carbon dioxide intake and slows photosynthesis.",
]
SUMMARY = "Plants turn light into chemical energy through photosynthesis."
TERMS = ["photosynthesis", "calvin", "rubisco", "glucose"]


def chunks():
    return build_chunks(PAGES)


class TestRetrieval:
    def test_stemming_matches_plural_and_verb_forms(self):
        assert stem("processes") == stem("process")
        assert stem("plants") == stem("plant")
        assert stem("capturing") == stem("capture") or stem("capturing") == "captur"
        assert tokenize("The plants are growing") == [stem("plants"), stem("growing")]

    def test_chunks_keep_page_numbers_and_skip_empty_pages(self):
        found = chunks()
        assert [c.page for c in found] == [1, 2, 4]
        assert [c.idx for c in found] == [0, 1, 2]

    def test_long_page_is_split_without_crossing_pages(self):
        sentence = "This is a perfectly ordinary sentence about nothing in particular. "
        found = build_chunks([sentence * 60, sentence * 5])
        assert len(found) > 2
        assert all(len(c.text) <= 1400 for c in found)
        assert found[-1].page == 2

    def test_search_finds_the_right_page(self):
        index = Index(chunks())
        top, _ = index.search("Which enzyme captures carbon dioxide?")[0]
        assert top.page == 2
        top, _ = index.search("what do dry climates do to save water")[0]
        assert top.page == 4

    def test_search_with_no_matching_words_returns_nothing(self):
        assert Index(chunks()).search("quantum entanglement") == []
        assert Index([]).search("anything") == []


class TestOfflineChat:
    def answer(self, question, history=()):
        return offline_answer(question, list(history), chunks(), SUMMARY, TERMS)

    def test_answers_from_the_document_with_page_numbers(self):
        result = self.answer("What does rubisco do?")
        assert "Rubisco" in result.text
        assert "(p. 2)" in result.text
        assert result.sources and result.sources[0].page == 2
        assert result.engine == "extractive"

    def test_summary_request_returns_the_summary(self):
        assert self.answer("Can you summarize this document?").text == SUMMARY

    def test_key_terms_request(self):
        assert "rubisco" in self.answer("list the key terms").text

    def test_unknown_topic_says_so_and_does_not_invent(self):
        result = self.answer("Explain quantum entanglement")
        assert "could not find" in result.text
        assert result.sources == []

    def test_short_follow_up_uses_the_previous_question(self):
        history = [
            {"role": "user", "content": "What does rubisco do?"},
            {"role": "assistant", "content": "It captures carbon dioxide."},
        ]
        result = self.answer("and where?", history)
        assert "(p. 2)" in result.text

    def test_answer_question_uses_offline_engine_without_a_key(self):
        result = answer_question("What is the Calvin cycle?", [], chunks(), SUMMARY, TERMS, settings=get_settings())
        assert isinstance(result, ChatAnswer)
        assert result.engine == "extractive"
        assert "Calvin" in result.text

    def test_history_is_cleaned_for_the_llm(self):
        history = [
            {"role": "assistant", "content": "orphan"},
            {"role": "user", "content": "one"},
            {"role": "user", "content": "two"},
            {"role": "assistant", "content": "three"},
        ]
        assert _normalise_history(history) == [
            {"role": "user", "content": "one\ntwo"},
            {"role": "assistant", "content": "three"},
        ]


class TestFlashcards:
    def test_cloze_cards_hide_the_term_and_keep_the_page(self):
        cards = cloze_cards(chunks(), TERMS)
        assert cards
        for card in cards:
            assert "_____" in card.question
            assert card.answer.lower() not in card.question.lower()
            assert card.page in (1, 2, 4)

    def test_make_flashcards_offline(self):
        cards, engine = make_flashcards(chunks(), SUMMARY, [], TERMS, settings=get_settings())
        assert engine == "extractive" and len(cards) >= 2


class TestNotesModels:
    def test_legacy_string_points_are_accepted(self):
        section = NoteSection(heading="A", points=["one", "two"])
        assert [p.text for p in section.points] == ["one", "two"]
        assert section.points[0].done is False and section.points[0].starred is False

    def test_update_payload_is_validated(self):
        ok = NotesUpdate(notes=[{"heading": " Topic ", "points": [{"text": " point ", "done": True}]}])
        assert ok.notes[0].heading == "Topic" and ok.notes[0].points[0].text == "point"
        for bad in (
            {"notes": [{"heading": "", "points": []}]},
            {"notes": [{"heading": "x", "points": [{"text": ""}]}]},
            {"notes": [{"heading": "x", "points": [{"text": "y" * 801}]}]},
        ):
            try:
                NotesUpdate(**bad)
            except ValueError:
                continue
            raise AssertionError(f"accepted {bad}")


def test_extract_pdf_returns_per_page_text(pdf_factory):
    extracted = extract_pdf(pdf_factory(pages=2))
    assert extracted.page_count == 2
    assert len(extracted.pages) == 2 and all("Photosynthesis" in p for p in extracted.pages)
