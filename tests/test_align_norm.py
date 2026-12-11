from storypipe.align import map_words, normalize_recognised, number_words
from storypipe.review import transcript_check


def test_number_words():
    assert number_words(5000) == ["five", "thousand"]
    assert number_words(1250042) == ["one", "million", "two", "hundred", "fifty", "thousand", "forty", "two"]


def test_numeral_fragments_merge_and_expand():
    rec = [{"word": "by", "start": 0.9, "end": 1.1}, {"word": "5", "start": 1.18, "end": 1.5}, {"word": ",000%.", "start": 1.56, "end": 2.4}]
    out = normalize_recognised(rec)
    assert [r["word"] for r in out] == ["by", "five", "thousand", "percent"]
    words, rep = map_words("by five thousand percent", rec, 48000 * 3, 48000, 0.8)
    assert rep["interpolated"] == [] and rep["numeral_split"] == ["five", "thousand", "percent"]
    assert abs(words[1]["start"] - 1.18) < 1e-6 and abs(words[3]["end"] - 2.4) < 1e-6


def test_transcript_check_normalizes_numerals():
    tc = transcript_check("You raised the price by five thousand percent", "You raised the price by 5,000%.")
    assert tc["wer"] == 0
