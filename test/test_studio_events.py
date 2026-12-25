"""Operator event sections preserve pending form values and stored events."""
import copy
import os

import pytest

from test_event_editor_model import make_event_screen

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in real Kivy widget checks',
)


@pytest.fixture
def event_screen(tmp_path):
    from kivy.clock import Clock
    from kivy.core.window import Window
    screen, store, event, _ = make_event_screen(tmp_path)
    yield screen, store, event
    screen.on_exit()
    Window.unbind(size=screen._on_window_resize)
    Window.unbind(size=screen.global_header._resize)
    Clock.unschedule(screen.global_header._clock)


def test_event_sections_keep_invalid_pending_fields_without_saving(event_screen):
    screen, store, event = event_screen
    saved = copy.deepcopy(store.get_event(event['id']))
    draft = copy.deepcopy(screen.model.draft)
    screen.name_input.text = 'Pending event name'
    screen.timing_inputs['countdown_first'].text = 'not a number'
    screen.branding_inputs['title'].text = 'Pending branding'
    assert screen.status_label.text == 'Unsaved changes'
    for section in ('capture', 'frames', 'branding', 'general'):
        assert screen.show_event_section(section)
        assert screen.event_section_host.children == [screen.event_sections[section]]
    assert screen.name_input.text == 'Pending event name'
    assert screen.timing_inputs['countdown_first'].text == 'not a number'
    assert screen.branding_inputs['title'].text == 'Pending branding'
    assert screen.model.draft == draft
    assert store.get_event(event['id']) == saved
    assert screen.has_unsaved_changes()


def test_search_filters_event_rows_without_changing_draft_or_store(event_screen):
    screen, store, event = event_screen
    second = store.create_event('Campus Gathering')
    before = copy.deepcopy(store.list_events())
    screen.name_input.text = 'Unfinished edit'
    screen.event_search.text = '  CAMPUS '
    assert [card.event_id for card in screen.project_cards] == [second['id']]
    assert screen.model.current_event_id == event['id']
    assert screen.name_input.text == 'Unfinished edit'
    screen.event_search.text = 'no matching event'
    assert not screen.project_cards
    assert 'No events match' in screen.events_hint.text
    screen.event_search.text = ''
    assert len(screen.project_cards) == 2
    assert store.list_events() == before


def test_save_in_any_section_includes_fields_from_other_sections(event_screen):
    screen, store, event = event_screen
    screen.name_input.text = 'Renamed event'
    screen.timing_inputs['countdown_next'].text = '9'
    screen.branding_inputs['subtitle'].text = 'New subtitle'
    screen.show_event_section('frames')
    assert screen.save_current()
    stored = store.get_event(event['id'])
    assert stored['name'] == 'Renamed event'
    assert stored['settings']['countdown_next'] == 9
    assert stored['branding']['subtitle'] == 'New subtitle'
    assert not screen.has_unsaved_changes()
    assert screen.detail_title.text == 'Renamed event'
