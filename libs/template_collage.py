import os
import json
import base64
import tempfile
import numpy as np
from kivy.logger import Logger

from libs import layout_document
from libs import layout_schema
from libs.file_utils import FileUtils, cv2


class TemplateCollage:
    """
    Collage class that loads configuration from JSON template files.
    """
    
    def __init__(self, template_path):
        """
        Initialize the collage from a JSON template file.
        
        Args:
            template_path: Path to the JSON template file
        """
        Logger.info(f'TemplateCollage: __init__({template_path})')
        
        self._template_path = template_path
        self._module_dir = os.path.dirname(os.path.abspath(__file__))
        self._template_dir = os.path.dirname(os.path.abspath(template_path))
        
        # Load template
        with open(template_path, 'r') as f:
            self._template = json.load(f)

        # Preview/dummy resources shared by the legacy and v3 rendering paths.
        # Load dummy images for preview
        self._dummies = [
            os.path.join(self._module_dir, '../assets/icons/dummy0.png'),
            os.path.join(self._module_dir, '../assets/icons/dummy1.png'),
            os.path.join(self._module_dir, '../assets/icons/dummy2.png'),
            os.path.join(self._module_dir, '../assets/icons/dummy3.png')
        ]

        # Cache for preview image (generate once)
        self._preview_cache = None

        # Cache for loaded background/foreground images
        self._background_cache = None
        self._foreground_cache = None
        self._foreground_resized_cache = None
        self._foreground_alpha_cache = None
        self._last_render_warnings = []

        # Layered schema v3 documents are parsed by the document adapter and
        # rendered by libs.layer_renderer via _assemble_v3. Unknown future
        # versions fail visibly (load_document raises) instead of being
        # silently reinterpreted. Legacy v1/v2 rendering below is unchanged.
        self._is_v3 = False
        self._document = None
        try:
            detected_version = layout_document.detect_version(self._template)
        except (TypeError, ValueError) as exc:
            Logger.warning(f'TemplateCollage: {template_path}: {exc}; treating as layout v2')
            detected_version = None

        if detected_version is not None and detected_version >= layout_document.SCHEMA_VERSION:
            self._document = layout_document.load_document(
                self._template, source_filename=template_path
            )
            self._is_v3 = True
            self._init_v3()
            return

        # Normalized view: legacy v1 documents migrate in memory (source = slot
        # index, centred crop at zoom 1.0). Template files are never rewritten.
        self._layout = layout_schema.normalize_layout(self._template)
        try:
            self._schema_version = layout_schema.detect_schema_version(self._template)
        except (TypeError, ValueError) as exc:
            Logger.warning(f'TemplateCollage: {template_path}: {exc}; treating as layout v2')
            self._schema_version = layout_schema.SCHEMA_VERSION
        self._is_v2 = self._schema_version >= layout_schema.SCHEMA_VERSION

        validation_errors = layout_schema.validate_layout(self._template)
        if validation_errors:
            Logger.warning(
                f'TemplateCollage: template {template_path} has validation errors: '
                f'{validation_errors}'
            )

        # Cache template properties
        self._name = self._template.get('name', 'Unnamed Template')
        self._description = self._template.get('description', '')
        self._page_width = self._layout['page']['width']
        self._page_height = self._layout['page']['height']
        self._photos = self._layout['photos']
        self._capture_count = layout_schema.get_capture_count(self._template)
        self._slot_sources = layout_schema.get_slot_sources(self._template)
        self._print_params = self._template.get('print_params', {})
        self._margin_percent = self._template.get('margin_percent', 5)
        self._duplicate_horizontal = self._template.get('duplicate_horizontal', False)
        self._duplicate_vertical = self._template.get('duplicate_vertical', False)
        
        # Store background and foreground (can be base64 or file path)
        self._background = self._template.get('background')
        self._foreground = self._template.get('foreground')

    def _init_v3(self):
        """Cache v3 document metadata while keeping the public getter contract."""
        document = self._document
        self._schema_version = layout_document.SCHEMA_VERSION
        self._is_v2 = False
        page = document.page
        self._name = document.name or os.path.splitext(os.path.basename(self._template_path))[0]
        self._description = document.description or ''
        self._page_width = int(page.width)
        self._page_height = int(page.height)
        self._page_dpi = int(page.dpi)
        self._photo_layers = [
            layer for layer in document.layers if getattr(layer, 'type', None) == 'photo'
        ]
        # Slots are layers in v3; the legacy _photos list is only used by the
        # v1/v2 rendering path. Capture metadata comes from the document adapter.
        self._photos = []
        self._capture_count = layout_document.capture_count(document)
        self._slot_sources = layout_document.capture_sources(document)
        self._print_params = dict(document.print_params)
        self._duplicate_horizontal = bool(document.duplicate_horizontal)
        self._duplicate_vertical = bool(document.duplicate_vertical)
        self._margin_percent = self._template.get('margin_percent', 5)
        self._background = None
        self._foreground = None

        validation_errors = layout_document.validate_document(document)
        if validation_errors:
            Logger.warning(
                f'TemplateCollage: template {self._template_path} has validation errors: '
                f'{validation_errors}'
            )
    
    def get_name(self):
        """Return the template name."""
        return self._name
    
    def get_description(self):
        """Return the template description."""
        return self._description

    def get_filename(self):
        """Return the template file name used by event settings (e.g. strip.json)."""
        return os.path.basename(self._template_path)
    
    def get_photos_required(self):
        """Return the number of photo slots (legacy API).

        Layout v2 slots may reuse a capture, so the number of camera captures is
        :meth:`get_capture_count`; this legacy method still returns the slot
        count for existing callers/templates. Layered v3 documents expose one
        slot per photo layer (decorative image/text layers create no captures).
        """
        if self._is_v3:
            return len(self._photo_layers)
        return len(self._photos)

    def get_capture_count(self):
        """Return the number of unique camera captures the layout needs.

        Capture count is ``max(source) + 1`` over the slots, so six slots using
        captures 0,1,2,0,1,2 need three captures. Legacy templates behave as
        before: one capture per slot.
        """
        return self._capture_count

    def get_capture_aspect_ratio(self):
        """Return the aspect ratio captures/previews should use.

        Layout v2/v3 slots crop independently, so this returns ``None`` to keep
        the full camera frame; legacy templates keep the first-slot ratio used
        by the existing capture flow.
        """
        if self._is_v2 or self._is_v3:
            return None
        return self.get_aspect_ratio()

    def get_slot_count(self):
        """Return the number of photo slots in the layout."""
        if self._is_v3:
            return len(self._photo_layers)
        return len(self._photos)

    def get_slot_sources(self):
        """Return the capture index used by each slot, in slot order."""
        return list(self._slot_sources)
    
    def get_aspect_ratio(self):
        """
        Return the aspect ratio (width/height) of the first photo slot.
        Used for camera preview and capture.
        Returns 1.0 for square, >1.0 for landscape, <1.0 for portrait.
        """
        if self._is_v3:
            if self._photo_layers:
                layer = self._photo_layers[0]
                try:
                    width = float(layer.width)
                    height = float(layer.height)
                except (TypeError, ValueError):
                    return 1.0
                if width > 0 and height > 0:
                    return width / height
            return 1.0
        if len(self._photos) > 0:
            width = self._photos[0]['width']
            height = self._photos[0]['height']
            return width / height
        return 1.0
    
    def get_print_params(self):
        """Return the print parameters."""
        return dict(self._print_params)

    def uses_print_version(self):
        """Return True when printing needs the generated _print collage."""
        return self._duplicate_horizontal or self._duplicate_vertical
    
    def _load_image(self, image_data, imread_flags=None, cache_key=None):
        """
        Load an image from either base64 data or file path with caching.
        
        Args:
            image_data: Either a base64 data URI (data:image/png;base64,...) or a file path
            imread_flags: OpenCV imread flags (default: IMREAD_UNCHANGED to preserve alpha)
            cache_key: Optional key for caching ('background' or 'foreground')
            
        Returns:
            Loaded image as numpy array, or None if loading failed
        """
        if imread_flags is None:
            imread_flags = cv2.IMREAD_UNCHANGED
        if not image_data:
            return None
        
        # Check cache first
        if cache_key == 'background' and self._background_cache is not None:
            return self._background_cache.copy()
        if cache_key == 'foreground' and self._foreground_cache is not None:
            return self._foreground_cache.copy()
            
        # Check if it's base64 data
        if isinstance(image_data, str) and image_data.startswith('data:image'):
            try:
                # Extract base64 data after the comma
                encoded = image_data.split(',', 1)[1]
                # Decode base64 to bytes
                img_bytes = base64.b64decode(encoded)
                # Convert to numpy array
                nparr = np.frombuffer(img_bytes, np.uint8)
                # Decode image
                img = cv2.imdecode(nparr, imread_flags)
                if img is None:
                    return None
                
                # Cache if requested
                if cache_key == 'background':
                    self._background_cache = img.copy()
                elif cache_key == 'foreground':
                    self._foreground_cache = img.copy()
                
                return img
            except Exception as e:
                Logger.error(f'Failed to decode base64 image: {e}')
                return None
        else:
            # It's a file path - resolve relative to template directory
            path = os.path.join(self._template_dir, image_data)
            if os.path.exists(path):
                img = cv2.imread(path, imread_flags)
                if img is None:
                    Logger.warning(f'Could not decode image file: {path}')
                    return None
                
                # Cache if requested
                if cache_key == 'background':
                    self._background_cache = img.copy()
                elif cache_key == 'foreground':
                    self._foreground_cache = img.copy()
                
                return img
            else:
                Logger.warning(f'Image file not found: {path}')
                return None
    
    def get_preview(self):
        """
        Generate a preview image using dummy photos.
        Cache the result to avoid regenerating on every call.
        
        Returns:
            Path to the generated preview image
        """
        # Return cached preview if already generated
        if self._preview_cache is not None:
            return self._preview_cache
        
        # Use dummy images for preview: one per unique capture (repeated slot
        # sources share the same dummy, exactly like the real capture flow).
        num_photos = self.get_capture_count()
        image_paths = [self._dummies[min(i, len(self._dummies) - 1)] for i in range(num_photos)]
        
        # Generate collage
        collage = self.assemble(image_paths)
        collage = FileUtils.resize(collage)
        
        # Dump to temp file (close the OS fd immediately to avoid leaking descriptors)
        fd, tmp_output = tempfile.mkstemp(suffix='.jpg')
        os.close(fd)
        FileUtils.write_image(tmp_output, collage)
        
        # Cache the result
        self._preview_cache = tmp_output
        return tmp_output
    
    def assemble(self, image_paths, output_path=None, for_print=False, *, strict=False):
        """
        Assemble photos into a collage based on the template.
        Simple approach: create canvas, apply background, paste photos (clipping if needed), apply foreground.

        Args:
            image_paths: Capture image paths indexed by capture source (length >=
                get_capture_count()). Repeated slot sources re-use the same capture.
            output_path: Optional path to save the output
            for_print: If True, apply duplication for printing. If False (default), don't duplicate.
            
        Returns:
            The assembled collage as a numpy array, exactly page.width x page.height
            (before optional print duplication).
        """
        Logger.info(f'TemplateCollage: assemble({len(image_paths)} images)')
        image_paths = list(image_paths or [])

        if for_print:
            from libs.layer_renderer import MAX_PAGE_PIXELS
            copies = (1 + int(self._duplicate_horizontal)) * (1 + int(self._duplicate_vertical))
            if self._page_width * self._page_height * copies > MAX_PAGE_PIXELS:
                raise ValueError('Print duplication exceeds the page pixel budget')
        if self._is_v3:
            return self._assemble_v3(image_paths, output_path=output_path, for_print=for_print, strict=strict)

        if strict:
            from libs.layer_renderer import MAX_PAGE_PIXELS, check_image_size
            from PIL import Image
            if not self._photos or self._page_width * self._page_height > MAX_PAGE_PIXELS:
                raise ValueError('Missing photo slots or page exceeds the pixel budget')
            for path in image_paths:
                with Image.open(path) as image:
                    check_image_size(image)
                    image.load()
        # Step 1: Create canvas with white background
        canvas = np.full((self._page_height, self._page_width, 3), 255, dtype=np.uint8)
        
        # Step 2: Apply background image if specified (resize to exact canvas size)
        if self._background:
            bg = self._load_image(self._background, cv2.IMREAD_COLOR, cache_key='background')
            if strict and bg is None:
                raise ValueError('Background artwork is unreadable')
            if bg is not None:
                bg = cv2.resize(bg, (self._page_width, self._page_height), interpolation=cv2.INTER_AREA)
                canvas = bg
        
        # Step 3: Place each photo according to template (clip if needed).
        # image_paths is indexed by capture source; repeated sources draw the
        # same capture in several slots without extra captures.
        loaded_images = {}
        for index, photo_spec in enumerate(self._photos):
            source = photo_spec.get('source', index)
            if not isinstance(source, int) or isinstance(source, bool) or source < 0:
                source = index
            if source >= len(image_paths):
                if strict:
                    raise ValueError(f'Missing capture {source}')
                Logger.warning(
                    f'TemplateCollage: slot {index} references capture {source} but only '
                    f'{len(image_paths)} image(s) were provided'
                )
                continue

            image_path = image_paths[source]
            if image_path not in loaded_images:
                loaded_images[image_path] = cv2.imread(image_path, cv2.IMREAD_COLOR)
            img = loaded_images[image_path]
            if img is None:
                if strict:
                    raise ValueError(f'Cannot decode capture {source}')
                Logger.warning(f'Could not load image: {image_path}')
                continue
            
            # Get photo specifications
            x = int(photo_spec['x'])
            y = int(photo_spec['y'])
            width = int(photo_spec['width'])
            height = int(photo_spec['height'])
            if strict and (x >= self._page_width or y >= self._page_height or width <= 0
                           or height <= 0 or x < 0 or y < 0 or width * height > MAX_PAGE_PIXELS):
                raise ValueError(f'Invalid photo geometry for slot {index}')
            if width <= 0 or height <= 0 or x < 0 or y < 0:
                Logger.warning(f'TemplateCollage: slot {index} has invalid geometry: {photo_spec}')
                continue

            # Crop in source pixels around the slot's normalized centre/zoom, then
            # resize to the slot size (default centre/zoom == legacy cover crop).
            crop = photo_spec.get('crop') or layout_schema.DEFAULT_CROP
            img_resized = FileUtils.resize_and_crop_zoom(
                img,
                (height, width),
                centre=(crop.get('x', 0.5), crop.get('y', 0.5)),
                zoom=crop.get('zoom', 1.0),
            )
            
            # Calculate actual dimensions we can paste (clip to canvas boundaries)
            paste_height = min(height, self._page_height - y, img_resized.shape[0])
            paste_width = min(width, self._page_width - x, img_resized.shape[1])
            
            # Only paste if there's space
            if paste_height > 0 and paste_width > 0:
                canvas[y:y + paste_height, x:x + paste_width] = img_resized[0:paste_height, 0:paste_width]
        
        # Step 4: Apply foreground overlay if specified (resize to exact canvas size)
        if self._foreground:
            overlay, alpha = self._get_foreground_overlay()
            if strict and overlay is None:
                raise ValueError('Foreground artwork is unreadable')
            if overlay is not None:
                canvas = self._apply_overlay(canvas, overlay, alpha)
        
        # Step 5: Save base collage (without duplication for web gallery)
        if output_path:
            FileUtils.write_image(output_path, canvas)
            
            # Create small preview
            small = FileUtils.resize(canvas)
            FileUtils.write_image(FileUtils.get_small_path(output_path), small)
        
        # Step 6: Apply duplication for printing if needed
        if for_print:
            if self._duplicate_horizontal:
                canvas = cv2.hconcat([canvas, canvas])
            if self._duplicate_vertical:
                canvas = cv2.vconcat([canvas, canvas])
            
            # Save print version if different from base
            if output_path and (self._duplicate_horizontal or self._duplicate_vertical):
                base, ext = os.path.splitext(output_path)
                print_path = f'{base}_print{ext or ".jpg"}'
                FileUtils.write_image(print_path, canvas)
                Logger.info(f'TemplateCollage: Saved print version to {print_path}')
        
        return canvas

    def _assemble_v3(self, image_paths, output_path=None, for_print=False, *, strict=False):
        """Render a layered v3 document through the shared layer renderer.

        Contract (docs/contracts/LAYOUT-V3.md section 2): the proof/preview and
        the final export use this same renderer, so a lossless export equals the
        proof exactly.  `render_document` never duplicates for print; the
        existing duplication/second-file behaviour is preserved here.
        """
        from libs.layer_renderer import last_render_warnings, render_document

        canvas = render_document(self._document, image_paths)
        self._last_render_warnings = last_render_warnings()
        if strict and self._last_render_warnings:
            raise ValueError(self._last_render_warnings[0])
        for warning in self._last_render_warnings:
            Logger.warning(f'TemplateCollage: {warning}')

        # Step 5: Save base collage (without duplication for web gallery)
        if output_path:
            FileUtils.write_image(output_path, canvas)

            # Create small preview
            small = FileUtils.resize(canvas)
            FileUtils.write_image(FileUtils.get_small_path(output_path), small)

        # Step 6: Apply duplication for printing if needed
        if for_print:
            if self._duplicate_horizontal:
                canvas = cv2.hconcat([canvas, canvas])
            if self._duplicate_vertical:
                canvas = cv2.vconcat([canvas, canvas])

            # Save print version if different from base
            if output_path and (self._duplicate_horizontal or self._duplicate_vertical):
                base, ext = os.path.splitext(output_path)
                print_path = f'{base}_print{ext or ".jpg"}'
                FileUtils.write_image(print_path, canvas)
                Logger.info(f'TemplateCollage: Saved print version to {print_path}')

        return canvas

    def _get_foreground_overlay(self):
        """Return the foreground resized once for this template's fixed canvas."""
        if self._foreground_resized_cache is None:
            overlay = self._load_image(self._foreground, cv2.IMREAD_UNCHANGED, cache_key='foreground')
            if overlay is None:
                return None, None
            self._foreground_resized_cache = cv2.resize(
                overlay, (self._page_width, self._page_height), interpolation=cv2.INTER_AREA
            )
            if self._foreground_resized_cache.ndim == 3 and self._foreground_resized_cache.shape[2] == 4:
                self._foreground_alpha_cache = self._foreground_resized_cache[:, :, 3].astype(np.float32) / 255.0
        return self._foreground_resized_cache, self._foreground_alpha_cache

    def _apply_overlay(self, image, overlay, alpha_overlay=None):
        """
        Apply an overlay image on top of the base image.
        
        Args:
            image: Base image (numpy array)
            overlay: Overlay image (numpy array, already resized to match base image)
            
        Returns:
            Image with overlay applied
        """
        if overlay.ndim == 2:
            overlay = cv2.cvtColor(overlay, cv2.COLOR_GRAY2BGR)
        if overlay.ndim == 3 and overlay.shape[2] == 4:  # If overlay has alpha channel
            if alpha_overlay is None:
                alpha_overlay = overlay[:, :, 3].astype(np.float32) / 255.0
            alpha_image = 1.0 - alpha_overlay
            
            for c in range(0, 3):
                image[:, :, c] = (alpha_overlay * overlay[:, :, c] + alpha_image * image[:, :, c])
        else:
            # If no alpha channel, just blend with some transparency (optional)
            alpha_overlay = 0.5  # This can be adjusted
            image = cv2.addWeighted(image, 1 - alpha_overlay, overlay, alpha_overlay, 0)
        
        return image


def load_templates(templates_dir=None):
    """
    Load all template files from a directory.

    Args:
        templates_dir: Optional directory containing template JSON files.
            Relative values resolve from the repo root as before (explicit
            argument behaviour is unchanged). ``None`` uses
            ``libs.app_paths.templates_dir()``: the repo ``templates/`` in
            development, ``~/Library/Application Support/PhotoBooth/templates``
            in the packaged .app, so the booth and the web editor read the same
            writable template directory.

    Returns:
        List of TemplateCollage instances
    """
    templates = []
    module_dir = os.path.dirname(os.path.abspath(__file__))

    if templates_dir is None:
        try:
            # Lazy import: app_paths is stdlib-only but optional for old installs.
            from libs.app_paths import templates_dir as default_templates_dir
            templates_path = os.fspath(default_templates_dir())
        except Exception as exc:
            Logger.warning(f'Could not resolve default templates directory: {exc}')
            templates_path = os.path.join(module_dir, '..', 'templates')
    else:
        templates_path = os.path.join(module_dir, '..', templates_dir)
    
    if not os.path.exists(templates_path):
        Logger.warning(f'Templates directory not found: {templates_path}')
        return templates
    
    # Load all JSON files
    for filename in sorted(os.listdir(templates_path)):
        if filename.endswith('.json'):
            template_path = os.path.join(templates_path, filename)
            try:
                template = TemplateCollage(template_path)
                templates.append(template)
                Logger.info(f'Loaded template: {template.get_name()} from {filename}')
            except Exception as e:
                Logger.error(f'Error loading template {filename}: {e}')
    
    return templates
