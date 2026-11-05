from libs.operator_preferences import DEFAULT_CAPTURE_MODE, read_capture_mode, write_capture_mode


def test_defaults_to_auto_and_round_trips(tmp_path):
    path = tmp_path / 'config.ini'
    path.write_text('[UI]\nLANGUAGE = en\n\n[Sharing]\nPORT = 5000\n', encoding='utf-8')
    assert read_capture_mode(path) == DEFAULT_CAPTURE_MODE == 'auto'
    write_capture_mode(path, 'manual')
    assert read_capture_mode(path) == 'manual'
    text = path.read_text(encoding='utf-8')
    assert '[UI]' in text and '[Sharing]' in text
    write_capture_mode(path, 'auto')
    assert read_capture_mode(path) == 'auto'


def test_invalid_mode_rejected_without_changing_file(tmp_path):
    path = tmp_path / 'config.ini'
    path.write_text('[Operator]\nCAPTURE_MODE = manual\n', encoding='utf-8')
    before = path.read_bytes()
    try:
        write_capture_mode(path, 'burst')
    except ValueError:
        pass
    else:
        raise AssertionError('invalid mode accepted')
    assert path.read_bytes() == before


def test_frame_selection_is_persisted_per_event(tmp_path):
    from libs.operator_preferences import read_frame_selection, write_frame_selection
    config = tmp_path / 'config.ini'
    config.write_text('[Operator]\nCAPTURE_MODE = auto\n', encoding='utf-8')
    write_frame_selection(config, 'event-a', 'frame-one.json')
    write_frame_selection(config, 'event-b', 'frame-two.json')
    assert read_frame_selection(config, 'event-a') == 'frame-one.json'
    assert read_frame_selection(config, 'event-b') == 'frame-two.json'
    assert read_frame_selection(config, 'event-c') == ''
    write_frame_selection(config, 'event-a', 'replacement.json')
    assert read_frame_selection(config, 'event-a') == 'replacement.json'
