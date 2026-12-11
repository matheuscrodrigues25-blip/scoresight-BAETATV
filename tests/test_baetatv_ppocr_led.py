import numpy as np

from ppocr_engine import class_groups, ctc_greedy


def test_led_vertical_stroke_alias_is_opt_in_and_numeric_only():
    characters = ["", "4", "1", "|", "｜"]
    probs = np.array(
        [
            [0.01, 0.95, 0.01, 0.02, 0.01],
            [0.95, 0.01, 0.01, 0.02, 0.01],
            [0.01, 0.01, 0.02, 0.91, 0.05],
        ],
        dtype=np.float32,
    )
    numeric = class_groups(characters, "0123456789", led_one=True)
    result, _, _ = ctc_greedy(numeric.reduce(probs), numeric.labels)
    assert result == "41"

    default = class_groups(characters, "0123456789")
    assert 3 not in default.columns
    assert 4 not in default.columns

    text = class_groups(characters, "0123456789ABC|", led_one=True)
    result, _, _ = ctc_greedy(text.reduce(probs), text.labels)
    assert result == "4|"
