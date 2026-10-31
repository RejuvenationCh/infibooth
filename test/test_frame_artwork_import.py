"""Frame import keeps captured-photo slots and immutable source artwork."""
import copy
import hashlib
from pathlib import Path

import pytest
from PIL import Image

from libs.layout_editor_model import LayoutEditorModel, LayoutEditorError
from libs import layout_document


def model(tmp_path):
    return LayoutEditorModel(templates_dir=tmp_path/'templates',
                             recovery_dir=tmp_path/'recovery')


def artwork(tmp_path, transparent=False, size=(1080,1920), name='Frame café.png'):
    p=tmp_path/name
    image=Image.new('RGBA' if transparent else 'RGB',size,(30,50,80,255) if transparent else (30,50,80))
    if transparent:
        image.putpixel((100,100),(0,0,0,0))
    image.save(p)
    return p


@pytest.mark.parametrize('transparent',[False,True])
def test_frame_import_uses_image_dimensions_and_safe_layer_order(tmp_path,transparent):
    m=model(tmp_path);m.new_layout(600,1800)
    photo=m.add_photo_layer(x=30,y=60,width=300,height=450,source=0)
    before=copy.deepcopy(layout_document.to_storage(m.document));p=artwork(tmp_path,transparent)
    digest=hashlib.sha256(p.read_bytes()).hexdigest()
    result=m.import_frame_artwork(p)
    assert (m.document.page.width,m.document.page.height)==(1080,1920)
    assert len(m.document.layers)==2 and layout_document.capture_count(m.document)==1
    frame=m.get_layer(result['layer_id']);assert frame.locked
    assert (frame.x,frame.y,frame.width,frame.height)==(0,0,1080,1920)
    assert m.document.layers[-1 if transparent else 0].id==frame.id
    assert result['placement']==('overlay' if transparent else 'background')
    slot=m.get_layer(photo);assert (slot.x,slot.y,slot.width,slot.height)==pytest.approx((54,64,540,480))
    assert layout_document.resolve_asset(m.document,frame.asset)==p.read_bytes()
    assert hashlib.sha256(p.read_bytes()).hexdigest()==digest
    m.undo();assert layout_document.to_storage(m.document)==before
    m.redo();assert len(m.document.layers)==2


def test_reimport_replaces_frame_and_keeps_existing_photo_sources(tmp_path):
    m=model(tmp_path);p=artwork(tmp_path)
    first=m.import_frame_artwork(p)
    slots=[m.add_photo_layer(source=i) for i in range(3)]
    before=[m.get_layer(i).to_dict() for i in slots]
    second=m.import_frame_artwork(artwork(tmp_path,True,name='new.png'))
    assert first['layer_id']==second['layer_id']
    assert len(m.document.layers)==4
    assert [m.get_layer(i).to_dict() for i in slots]==before
    assert m.document.layers[-1].id==second['layer_id']
    assert layout_document.capture_count(m.document)==3


@pytest.mark.parametrize('kind',['missing','invalid','oversized'])
def test_invalid_frame_does_not_partially_mutate_document(tmp_path,kind):
    m=model(tmp_path);m.add_photo_layer();before=layout_document.to_storage(m.document)
    p=tmp_path/'bad.png'
    if kind=='invalid':p.write_bytes(b'not an image')
    if kind=='oversized':p=artwork(tmp_path,size=(10001,100),name='large.png')
    with pytest.raises(LayoutEditorError):m.import_frame_artwork(p)
    assert layout_document.to_storage(m.document)==before


def test_oversized_payload_is_bounded_before_image_decoding(tmp_path, monkeypatch):
    m = model(tmp_path)
    p = artwork(tmp_path)
    with p.open('ab') as stream:
        stream.truncate(layout_document.MAX_ASSET_LENGTH + 1)
    before = layout_document.to_storage(m.document)
    def unbounded_read(*args, **kwargs):
        pytest.fail('Artwork importer used an unbounded read_bytes')
    monkeypatch.setattr(Path, 'read_bytes', unbounded_read)
    with pytest.raises(LayoutEditorError, match='too large'):
        m.import_frame_artwork(p)
    assert layout_document.to_storage(m.document) == before
