import pytest

from libs.sony_models import camera_model_matches, is_sony_model, normalize_model_name


@pytest.mark.parametrize('raw', [
    'Sony ZV-E10 (Control)',
    '  sony   zv-e10  ',
    'Sony ZV-E10 (PC Control)',
    'Sony ZV-E10 (PTP)',
])
def test_zv_e10_variants_normalize_to_the_same_base(raw):
    assert normalize_model_name(raw) == 'sony zv-e10'


@pytest.mark.parametrize('model', [
    'Sony ILCE-7M4',
    'Sony ILCE-7M4 (Control)',
    'Sony ZV-E1',
    'Sony DSC-RX100M7',
    'Sony Alpha 7 IV',
    'sony a7c ii',
    'ILCE-7M4',
])
def test_sony_models_are_recognized(model):
    assert is_sony_model(model)


def test_non_sony_models_are_not_recognized():
    assert not is_sony_model('Nikon Z 8')
    assert not is_sony_model('Fujifilm X-T5')
    assert not is_sony_model(None)


@pytest.mark.parametrize('configured,detected', [
    ('Sony ZV-E10 (Control)', 'Sony ZV-E10'),
    ('Sony ZV-E10', 'Sony ZV-E10 (Control)'),
    ('Sony ILCE-7M4', 'Sony ILCE-7M4 (Control)'),
    ('Sony', 'Sony ILCE-7M4'),
    ('sony camera', 'Sony ZV-E1'),
    (None, 'Sony DSC-RX100M7'),
])
def test_compatible_sony_models_match(configured, detected):
    assert camera_model_matches(configured, detected)


@pytest.mark.parametrize('configured,detected', [
    ('Sony', 'Nikon Z 8'),
    ('Sony ILCE-7M4', 'Sony ILCE-7M4A'),
    ('Nikon Z 8', 'Sony ILCE-7M4'),
])
def test_incompatible_models_do_not_match(configured, detected):
    assert not camera_model_matches(configured, detected)
