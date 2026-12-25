"""Fake-binding tests for the python-gphoto2 compatibility adapter.

No native camera or USB access: a fake ``gphoto2`` module is injected as the
adapter binding. The fake native file deliberately fails if used after release,
so the tests prove the adapter owns its bytes before dropping native objects.
"""

import sys
import weakref
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1]))

import libs.gphoto2 as gphoto2_adapter


class FakeGPhoto2Error(Exception):
    def __init__(self, code):
        self.code = code
        self.string = f'fake gphoto error {code}'
        super().__init__(f'[{code}] {self.string}')


class FakeCameraText:
    def __init__(self, text):
        self._text = text

    def __str__(self):
        return self._text


class FakeCameraFilePath:
    def __init__(self, folder='/store_00010001/DCIM/100MSDCF', name='DSC0001.JPG'):
        self.folder = folder
        self.name = name


class FakeNativeFile:
    """Behaves like a native CameraFile and records use-after-release."""

    def __init__(self, data, name='DSC0001.JPG'):
        self._data = data
        self._name = name
        self.released = False
        self.saved_paths = []

    def get_data_and_size(self):
        assert not self.released, 'native file used after release'
        return self._data

    def save(self, filename):
        assert not self.released, 'native file used after release'
        self.saved_paths.append(filename)
        Path(filename).write_bytes(self._data)

    def get_name(self):
        return self._name

    def clean(self):
        self.released = True


class FakeCameraList:
    def __init__(self, pairs=()):
        self._pairs = list(pairs)

    def count(self):
        return len(self._pairs)

    def get_name(self, index):
        return self._pairs[index][0]

    def get_value(self, index):
        return self._pairs[index][1]


class FakeAbilities:
    def __init__(self, binding, owner, model):
        self._binding = binding
        self._owner_ref = weakref.ref(owner)
        self.model = model

    def owner_alive(self):
        return self._owner_ref() is not None


class FakeAbilitiesList:
    def __init__(self, binding):
        self._binding = binding

    def load(self):
        if self._binding.abilities_load_error:
            raise self._binding.abilities_load_error

    def lookup_model(self, model):
        if model not in self._binding.models:
            raise FakeGPhoto2Error(-13)
        return self._binding.models.index(model)

    def __getitem__(self, index):
        return FakeAbilities(self._binding, self, self._binding.models[index])


class FakePortInfo:
    def __init__(self, binding, owner, path):
        self._binding = binding
        self._owner_ref = weakref.ref(owner)
        self.path = path

    def owner_alive(self):
        return self._owner_ref() is not None


class FakePortInfoList:
    def __init__(self, binding):
        self._binding = binding

    def load(self):
        if self._binding.ports_load_error:
            raise self._binding.ports_load_error

    def lookup_path(self, path):
        if path not in self._binding.ports:
            raise FakeGPhoto2Error(-15)
        return self._binding.ports.index(path)

    def __getitem__(self, index):
        return FakePortInfo(self._binding, self, self._binding.ports[index])


class FakeCamera:
    def __init__(self, binding):
        self._binding = binding
        self.abilities = None
        self.port_info = None
        self.init_calls = 0
        self.exit_calls = 0
        self.capture_calls = 0
        self.preview_calls = 0
        self.trigger_calls = 0
        self.committed_configs = []
        self.capture_error = binding.capture_error
        self.last_file_get = None
        self._config = binding.config
        self.capture_bytes = b'\xff\xd8camera-jpeg-bytes\xff\xd9'
        self.preview_bytes = b'\xff\xd8preview-bytes\xff\xd9'

    def init(self):
        if self._binding.init_error:
            raise self._binding.init_error
        self.init_calls += 1

    def exit(self):
        self.exit_calls += 1

    def capture(self, capture_type):
        self.capture_calls += 1
        if self.capture_error:
            raise self.capture_error
        return FakeCameraFilePath()

    def file_get(self, folder, filename, file_type):
        self.last_file_get = (folder, filename, file_type)
        return FakeNativeFile(self.capture_bytes)

    def capture_preview(self):
        self.preview_calls += 1
        return FakeNativeFile(self.preview_bytes, name='preview.jpg')

    def get_summary(self):
        return FakeCameraText('Model: Sony ZV-E10 (Control)\nManufacturer: Sony Corporation')

    def get_config(self):
        return self._config

    def set_config(self, config):
        self.committed_configs.append(config)

    def set_abilities(self, abilities):
        if hasattr(abilities, 'owner_alive') and not abilities.owner_alive():
            raise RuntimeError('native abilities used after their owner list was collected')
        self.abilities = abilities

    def set_port_info(self, port_info):
        if hasattr(port_info, 'owner_alive') and not port_info.owner_alive():
            raise RuntimeError('native port info used after its owner list was collected')
        self.port_info = port_info

    def trigger_capture(self):
        self.trigger_calls += 1


class FakeWidget:
    def __init__(self, name, value=None, widget_type=2, readonly=False,
                 choices=(), children=()):
        self._name = name
        self.value = value
        self._type = widget_type
        self._readonly = readonly
        self._choices = list(choices)
        self._children = list(children)
        self.set_values = []

    def get_name(self):
        return self._name

    def get_value(self):
        return self.value

    def set_value(self, value):
        self.value = value
        self.set_values.append(value)

    def get_type(self):
        return self._type

    def get_readonly(self):
        return self._readonly

    def get_choices(self):
        return iter(self._choices)

    def get_label(self):
        return self._name

    def get_info(self):
        return ''

    def count_children(self):
        return len(self._children)

    def get_child(self, index):
        return self._children[index]

    def get_child_by_name(self, name):
        for child in self._children:
            if child.get_name() == name:
                return child
        raise FakeGPhoto2Error(-2)


class FakeBinding:
    GP_CAPTURE_IMAGE = 0
    GP_FILE_TYPE_NORMAL = 1
    GP_VERSION_SHORT = 0
    GP_ERROR_MODEL_NOT_FOUND = -13
    GP_ERROR_CAMERA_BUSY = -53
    GP_ERROR_BAD_PARAMETERS = -2
    GP_WIDGET_TEXT = 2
    GP_WIDGET_RANGE = 3
    GP_WIDGET_TOGGLE = 5
    GP_WIDGET_RADIO = 7
    GP_WIDGET_MENU = 8
    GP_WIDGET_DATE = 4
    GPhoto2Error = FakeGPhoto2Error

    def __init__(self):
        self.detected = []
        self.models = []
        self.ports = []
        self.instances = []
        self.config = FakeWidget('main', children=())
        self.autodetect_error = None
        self.abilities_load_error = None
        self.ports_load_error = None
        self.init_error = None
        self.capture_error = None
        binding = self

        class Camera(FakeCamera):
            def __init__(self):
                super().__init__(binding)
                binding.instances.append(self)

            @classmethod
            def autodetect(cls):
                if binding.autodetect_error:
                    raise binding.autodetect_error
                return FakeCameraList(binding.detected)

        self.Camera = Camera
        self.CameraList = FakeCameraList
        self.CameraAbilitiesList = lambda: FakeAbilitiesList(binding)
        self.PortInfoList = lambda: FakePortInfoList(binding)

    def gp_library_version(self, verbose):
        return ('2.5.34', 'fake libgphoto2')

    @property
    def last_camera(self):
        return self.instances[-1]


@pytest.fixture
def binding(monkeypatch):
    fake = FakeBinding()
    monkeypatch.setattr(gphoto2_adapter, '_binding', fake)
    monkeypatch.setattr(gphoto2_adapter, '_binding_error', None)
    return fake


def test_camera_list_returns_model_port_pairs(binding):
    binding.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]

    cameras = gphoto2_adapter.cameraList()

    assert cameras.count() == 1
    assert cameras.get() == [('Sony ZV-E10 (Control)', 'usb:001,004')]


def test_camera_list_translates_binding_error(binding):
    binding.autodetect_error = FakeGPhoto2Error(-8)

    with pytest.raises(gphoto2_adapter.libgphoto2error) as error:
        gphoto2_adapter.cameraList()

    assert error.value.result == -8
    assert 'fake gphoto error -8' in error.value.message


def test_missing_binding_raises_dependency_error(monkeypatch):
    monkeypatch.setattr(gphoto2_adapter, '_binding', None)
    monkeypatch.setattr(gphoto2_adapter, '_binding_error', ImportError('no module'))

    with pytest.raises(gphoto2_adapter.GPhoto2DependencyError) as error:
        gphoto2_adapter.cameraList()

    assert 'python-gphoto2' in str(error.value)
    assert gphoto2_adapter.binding_available() is False
    assert 'no module' in gphoto2_adapter.dependency_error()


def test_binding_available_reports_library_version(binding):
    assert gphoto2_adapter.binding_available() is True
    assert gphoto2_adapter.dependency_error() is None
    assert gphoto2_adapter.library_version() == '2.5.34'


def test_driver_ability_flags_are_copied_while_handle_is_live(binding, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(binding, 'GP_OPERATION_CAPTURE_IMAGE', 1, raising=False)
    monkeypatch.setattr(binding, 'GP_OPERATION_CAPTURE_PREVIEW', 8, raising=False)
    monkeypatch.setattr(binding, 'GP_OPERATION_CONFIG', 16, raising=False)
    camera = gphoto2_adapter.camera()
    monkeypatch.setattr(binding.last_camera, 'get_abilities',
                        lambda: SimpleNamespace(operations=17), raising=False)
    assert camera.capabilities == {'still': True, 'preview': False, 'config': True}
    camera.close()


def test_auto_camera_initializes_without_explicit_abilities(binding):
    gphoto2_adapter.camera().close()

    assert binding.last_camera.init_calls == 1
    assert binding.last_camera.abilities is None


def test_model_selection_sets_abilities_and_detected_port(binding):
    binding.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]
    binding.models = ['Sony ZV-E10 (Control)']
    binding.ports = ['usb:001,004']

    gphoto2_adapter.camera(model='Sony ZV-E10 (Control)').close()

    selected = binding.last_camera
    assert selected.abilities.model == 'Sony ZV-E10 (Control)'
    assert selected.port_info.path == 'usb:001,004'
    assert selected.init_calls == 1


def test_model_selection_matches_replugged_camera_on_new_port(binding):
    binding.detected = [('Sony ZV-E10 (Control)', 'usb:002,009')]
    binding.models = ['Sony ZV-E10 (Control)']
    binding.ports = ['usb:002,009']

    gphoto2_adapter.camera(model='Sony ZV-E10 (Control)').close()

    selected = binding.last_camera
    assert selected.port_info.path == 'usb:002,009'
    assert selected.init_calls == 1


def test_model_selection_forwards_configured_port(binding):
    binding.detected = [('Sony ZV-E10 (Control)', 'usb:003,010')]
    binding.models = ['Sony ZV-E10 (Control)']
    binding.ports = ['usb:003,010']

    gphoto2_adapter.camera(model='Sony ZV-E10 (Control)', port='usb:003,010').close()

    assert binding.last_camera.port_info.path == 'usb:003,010'
    assert binding.last_camera.init_calls == 1


def test_port_selection_uses_detected_model(binding):
    binding.detected = [('Canon EOS 2000D', 'usb:004,001')]
    binding.models = ['Canon EOS 2000D']
    binding.ports = ['usb:004,001']

    gphoto2_adapter.camera(port='usb:004,001').close()

    assert binding.last_camera.abilities.model == 'Canon EOS 2000D'
    assert binding.last_camera.init_calls == 1


def test_ambiguous_model_selection_fails_actionably(binding):
    binding.detected = [
        ('Sony ZV-E10 (Control)', 'usb:001,004'),
        ('Sony ZV-E10 (Control)', 'usb:002,005'),
    ]
    binding.models = ['Sony ZV-E10 (Control)']
    binding.ports = ['usb:001,004', 'usb:002,005']

    with pytest.raises(gphoto2_adapter.libgphoto2error) as error:
        gphoto2_adapter.camera(model='Sony ZV-E10 (Control)')

    message = error.value.message
    assert 'usb:001,004' in message and 'usb:002,005' in message
    assert 'PORT' in message
    assert binding.last_camera.init_calls == 0
    assert binding.last_camera.exit_calls == 1


def test_missing_selected_model_never_initializes_arbitrary_camera(binding):
    binding.detected = [('Canon EOS 2000D', 'usb:004,001')]
    binding.models = ['Canon EOS 2000D']

    with pytest.raises(gphoto2_adapter.libgphoto2error) as error:
        gphoto2_adapter.camera(model='Sony ZV-E10 (Control)')

    assert 'Sony ZV-E10 (Control)' in error.value.message
    assert 'Canon EOS 2000D' in error.value.message
    assert binding.last_camera.init_calls == 0
    assert binding.last_camera.exit_calls == 1


def test_capture_preview_returns_owned_bytes_and_releases_native_file(binding):
    camera = gphoto2_adapter.camera()
    preview = camera.capture_preview()

    data = preview.get_data()

    assert data == binding.last_camera.preview_bytes
    assert isinstance(data, bytes)
    # The native file was released; using the wrapper again must not touch it.
    with pytest.raises(RuntimeError):
        preview.get_data()
    camera.close()


def test_capture_image_with_unicode_destination_saves_bytes(binding, tmp_path):
    camera = gphoto2_adapter.camera()
    destination = tmp_path / 'originals' / '日本語' / 'capture.jpg'

    result = camera.capture_image(str(destination))

    assert result is None
    assert destination.read_bytes() == binding.last_camera.capture_bytes
    native = binding.last_camera
    assert native.last_file_get == (
        '/store_00010001/DCIM/100MSDCF', 'DSC0001.JPG', 1)
    camera.close()


def test_capture_image_without_destination_returns_owned_file(binding):
    camera = gphoto2_adapter.camera()

    captured = camera.capture_image()

    assert captured.get_data() == binding.last_camera.capture_bytes
    camera.close()


def test_capture_error_is_translated(binding):
    binding.capture_error = FakeGPhoto2Error(-53)
    camera = gphoto2_adapter.camera()

    with pytest.raises(gphoto2_adapter.libgphoto2error) as error:
        camera.capture_image()

    assert error.value.result == -53
    camera.close()


def test_camera_file_save_uses_utf8_path(binding, tmp_path):
    fake_file = FakeNativeFile(b'data')
    wrapped = gphoto2_adapter.cameraFile(fake_file)
    destination = tmp_path / 'originals' / '写真.jpg'

    wrapped.save(str(destination))

    assert destination.read_bytes() == b'data'
    assert fake_file.saved_paths == [str(destination)]


def test_summary_returns_text(binding):
    camera = gphoto2_adapter.camera()

    assert 'Sony ZV-E10 (Control)' in camera.summary()
    camera.close()


def test_config_paths_choices_and_readonly(binding):
    iso = FakeWidget('iso', value='100', choices=('100', '200'), readonly=True)
    capturesettings = FakeWidget('capturesettings', children=(iso,))
    binding.config = FakeWidget('main', children=(capturesettings,))
    camera = gphoto2_adapter.camera()

    config = camera.get_config()

    assert config is not None
    assert config.get_path('/main/capturesettings/iso').get_value() == '100'
    assert config.get_path('/main/capturesettings/missing') is None
    assert config.list_paths() == ['/main/capturesettings/iso']
    assert config.get_path('/main/capturesettings/iso').get_choices() == ('100', '200')
    assert config.get_path('/main/capturesettings/iso').is_readonly() is True
    camera.close()


def test_config_set_value_coerces_by_widget_type(binding):
    aperture = FakeWidget('f-number', value='8', widget_type=7)
    exposure = FakeWidget('exposure', value=1.0, widget_type=3)
    capture_target = FakeWidget('capture', value=0, widget_type=5)
    binding.config = FakeWidget('main', children=(aperture, exposure, capture_target))
    camera = gphoto2_adapter.camera()
    config = camera.get_config()

    config.get_path('/main/f-number').set_value('f/2.8')
    config.get_path('/main/exposure').set_value('2.5')
    config.get_path('/main/capture').set_value('1')

    assert aperture.value == 'f/2.8'
    assert exposure.value == 2.5
    assert capture_target.value == 1
    camera.close()


def test_commit_config_passes_widget_to_native_camera(binding):
    binding.config = FakeWidget('main', children=())
    camera = gphoto2_adapter.camera()
    config = camera.get_config()

    camera.commit_config(config)

    assert binding.last_camera.committed_configs == [binding.config]
    camera.close()


def test_trigger_capture(binding):
    camera = gphoto2_adapter.camera()

    camera.trigger_capture()

    assert binding.last_camera.trigger_calls == 1
    camera.close()


def test_close_is_idempotent(binding):
    camera = gphoto2_adapter.camera()

    camera.close()
    camera.close()

    assert binding.last_camera.exit_calls == 1


def test_capture_after_close_raises(binding):
    camera = gphoto2_adapter.camera()
    camera.close()

    with pytest.raises(RuntimeError):
        camera.capture_preview()


def test_init_failure_translates_and_releases_native_camera(binding):
    binding.init_error = FakeGPhoto2Error(-53)

    with pytest.raises(gphoto2_adapter.libgphoto2error) as error:
        gphoto2_adapter.camera()

    assert error.value.result == -53
    assert binding.last_camera.exit_calls == 1


def test_libgphoto2error_preserves_result_and_message():
    error = gphoto2_adapter.libgphoto2error(-60, 'Could not lock the device')

    assert error.result == -60
    assert error.message == 'Could not lock the device'
    assert str(error) == 'Could not lock the device (-60)'


def test_explicit_selection_keeps_native_owner_lists_alive(binding):
    """Regression: the ZV-E10 SIGSEGV when selection proxies outlived their lists.

    The SWIG CameraAbilities/GPPortInfo objects point into memory owned by their
    ability/port-info lists; the adapter must keep both lists referenced until the
    native camera has consumed them (and while it is open).
    """
    binding.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]
    binding.models = ['Sony ZV-E10 (Control)']
    binding.ports = ['usb:001,004']

    camera = gphoto2_adapter.camera(model='Sony ZV-E10 (Control)')

    selected = binding.last_camera
    assert selected.abilities is not None
    assert selected.port_info is not None
    assert selected.abilities.owner_alive()
    assert selected.port_info.owner_alive()
    assert camera._selection_keepalive is not None

    camera.close()
    assert camera._selection_keepalive is None
