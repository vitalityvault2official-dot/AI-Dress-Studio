# -*- coding: utf-8 -*-
"""
AI Style & Dress Studio
Complete offline Android application built with Python & KivyMD.
Compatible with Buildozer + GitHub Actions for arm64-v8a APK compilation.

Supports both:
- Image-to-Image (img2img, strength 0.60) with side-by-side Real Image (left) and
  Style / Dress Image (right), persistent selection with top-right 'X' clear buttons,
  Edit / Dress Prompt below, and interactive StencilView Before/After comparison slider
- Text-to-Image (txt2img) with full-width prompt, aspect ratios (1:1, 3:4, 9:16),
  and standard output preview
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

import requests
from PIL import Image as PILImage

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp
from kivy.properties import NumericProperty, StringProperty
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.stencilview import StencilView
from kivy.utils import platform

from kivymd.app import MDApp
from kivymd.toast import toast
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.button import MDFillRoundFlatIconButton, MDIconButton, MDRaisedButton
from kivymd.uix.card import MDCard
from kivymd.uix.filemanager import MDFileManager
from kivymd.uix.label import MDLabel
from kivymd.uix.progressbar import MDProgressBar
from kivymd.uix.scrollview import MDScrollView
from kivymd.uix.textfield import MDTextField
from kivymd.uix.toolbar import MDTopAppBar


if platform == "android":
    from android import activity, mActivity
    from android.permissions import Permission, request_permissions
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    BuildVersion = autoclass("android.os.Build$VERSION")
    Environment = autoclass("android.os.Environment")
    MediaStoreImagesMedia = autoclass("android.provider.MediaStore$Images$Media")
    MediaStoreDownloads = autoclass("android.provider.MediaStore$Downloads")
    ContentValues = autoclass("android.content.ContentValues")
    MediaScannerConnection = autoclass("android.media.MediaScannerConnection")
    OpenableColumns = autoclass("android.provider.OpenableColumns")


REQ_PICK_MODEL = 1001
REQ_PICK_REAL_IMAGE = 1002
REQ_PICK_STYLE_IMAGE = 1003

ASPECT_RATIOS = {
    "1:1": (512, 512),
    "3:4": (576, 768),
    "9:16": (576, 1024),
}


class StencilOverlay(StencilView):
    """Clips the 'After' generated image dynamically according to split_ratio."""

    pass


class BeforeAfterSlider(FloatLayout):
    """Interactive split-screen comparison viewer using Kivy StencilView."""

    before_source = StringProperty("")
    after_source = StringProperty("")
    split_ratio = NumericProperty(0.5)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.size_hint_y = None
        self.height = dp(300)

        with self.canvas.before:
            Color(0.08, 0.08, 0.12, 1)
            self._bg_rect = Rectangle(pos=self.pos, size=self.size)

        self.before_img = Image(
            source="",
            allow_stretch=True,
            keep_ratio=True,
            size_hint=(1, 1),
            pos_hint={"x": 0, "y": 0},
        )
        self.add_widget(self.before_img)

        self.stencil = StencilOverlay(size_hint=(None, 1), pos_hint={"y": 0})
        self.after_img = Image(
            source="",
            allow_stretch=True,
            keep_ratio=True,
            size_hint=(None, None),
        )
        self.stencil.add_widget(self.after_img)
        self.add_widget(self.stencil)

        self.before_badge = MDLabel(
            text="BEFORE",
            theme_text_color="Custom",
            text_color=(1, 1, 1, 0.9),
            font_style="Overline",
            bold=True,
            size_hint=(None, None),
            size=(dp(72), dp(24)),
            pos_hint={"x": 0.03, "top": 0.96},
            halign="center",
        )
        self.after_badge = MDLabel(
            text="AFTER",
            theme_text_color="Custom",
            text_color=(0.95, 0.78, 0.45, 1),
            font_style="Overline",
            bold=True,
            size_hint=(None, None),
            size=(dp(72), dp(24)),
            pos_hint={"right": 0.97, "top": 0.96},
            halign="center",
        )
        self.add_widget(self.before_badge)
        self.add_widget(self.after_badge)

        self.bind(pos=self._update_layout, size=self._update_layout, split_ratio=self._update_layout)
        self.bind(before_source=self._on_sources_changed, after_source=self._on_sources_changed)

    def _on_sources_changed(self, *_args):
        self.before_img.source = self.before_source
        self.after_img.source = self.after_source
        if self.before_source:
            self.before_img.reload()
        if self.after_source:
            self.after_img.reload()
        self._update_layout()

    def _update_layout(self, *_args):
        self._bg_rect.pos = self.pos
        self._bg_rect.size = self.size

        split_x = self.x + (self.width * max(0.05, min(0.95, self.split_ratio)))
        self.stencil.pos = (split_x, self.y)
        self.stencil.size = (max(0, self.right - split_x), self.height)
        self.after_img.pos = self.pos
        self.after_img.size = self.size

        self.canvas.after.clear()
        if self.before_source or self.after_source:
            with self.canvas.after:
                Color(0.88, 0.70, 0.42, 0.95)
                Line(points=[split_x, self.y, split_x, self.top], width=dp(1.8))
                cy = self.center_y
                Color(0.14, 0.13, 0.20, 1)
                Rectangle(pos=(split_x - dp(14), cy - dp(14)), size=(dp(28), dp(28)))
                Color(0.88, 0.70, 0.42, 1)
                Line(rectangle=(split_x - dp(14), cy - dp(14), dp(28), dp(28)), width=dp(1.5))

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            touch.grab(self)
            self._update_split_from_touch(touch.x)
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self:
            self._update_split_from_touch(touch.x)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(touch)
            return True
        return super().on_touch_up(touch)

    def _update_split_from_touch(self, touch_x):
        if self.width <= 0:
            return
        ratio = (touch_x - self.x) / float(self.width)
        self.split_ratio = max(0.05, min(0.95, ratio))


class AIStyleDressStudioApp(MDApp):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.generation_mode = "img2img"  # "img2img" or "txt2img"
        self.selected_aspect_ratio = "1:1"
        self.prompt_text_value = ""

        self.model_path = ""
        self.model_display_name = "No .gguf model loaded"
        self.real_image_path = ""
        self.style_image_path = ""
        self.generated_image_path = ""
        self.last_generation_mode = "img2img"

        self.is_generating = False
        self.is_downloading = False
        self._file_manager = None
        self._active_picker_target = None

    def build(self):
        self.title = "AI Style & Dress Studio"
        self.theme_cls.theme_style = "Dark"
        self.theme_cls.primary_palette = "DeepPurple"
        self.theme_cls.accent_palette = "Amber"
        Window.softinput_mode = "below_target"

        self._init_storage_dirs()
        self._load_session_state()
        self._request_android_permissions()
        if platform == "android":
            activity.bind(on_activity_result=self._on_android_activity_result)

        root = MDBoxLayout(orientation="vertical", md_bg_color=(0.055, 0.055, 0.082, 1))

        toolbar = MDTopAppBar(
            title="AI Style & Dress Studio",
            elevation=2,
            md_bg_color=(0.085, 0.082, 0.125, 1),
            specific_text_color=(0.95, 0.93, 0.98, 1),
        )
        root.add_widget(toolbar)

        scroll = MDScrollView(do_scroll_x=False)
        content = MDBoxLayout(
            orientation="vertical",
            spacing=dp(14),
            padding=[dp(14), dp(14), dp(14), dp(28)],
            size_hint_y=None,
        )
        content.bind(minimum_height=content.setter("height"))

        # 1. Custom Offline Model Loader Card
        content.add_widget(self._build_model_loader_card())

        # 2. Mode Switcher Tabs + Persistent Workspace (img2img vs txt2img)
        content.add_widget(self._build_workspace_card())

        # 3. Built-in Internet Style Downloader (auto-loads into Right Style / Dress Box)
        content.add_widget(self._build_downloader_card())

        # 4. Single 'Generate Offline' Button + Progress
        content.add_widget(self._build_generate_section())

        # 5. Output Viewer (Before/After Slider for img2img OR Standard Preview for txt2img)
        content.add_widget(self._build_output_card())

        # 6. One-Click Save PNG to Gallery & Downloads
        content.add_widget(self._build_export_section())

        scroll.add_widget(content)
        root.add_widget(scroll)

        self._refresh_workspace_mode()
        self._refresh_output_viewer()
        return root

    def _init_storage_dirs(self):
        base = Path(self.user_data_dir)
        self.models_dir = base / "models"
        self.inputs_dir = base / "inputs"
        self.styles_dir = base / "styles"
        self.outputs_dir = base / "outputs"
        self.session_file = base / "session_state.json"
        for folder in (self.models_dir, self.inputs_dir, self.styles_dir, self.outputs_dir):
            folder.mkdir(parents=True, exist_ok=True)

    def _save_session_state(self):
        try:
            payload = {
                "model_path": self.model_path,
                "real_image_path": self.real_image_path,
                "style_image_path": self.style_image_path,
                "prompt_text_value": self.prompt_text_value,
            }
            with open(self.session_file, "w", encoding="utf-8") as f:
                json.dump(payload, f)
        except Exception:
            pass

    def _load_session_state(self):
        try:
            if not self.session_file.is_file():
                return
            with open(self.session_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
            m_path = payload.get("model_path", "")
            r_path = payload.get("real_image_path", "")
            s_path = payload.get("style_image_path", "")
            if m_path and os.path.isfile(m_path):
                self.model_path = m_path
            if r_path and os.path.isfile(r_path):
                self.real_image_path = r_path
            if s_path and os.path.isfile(s_path):
                self.style_image_path = s_path
            self.prompt_text_value = payload.get("prompt_text_value", "")
        except Exception:
            pass

    def _request_android_permissions(self):
        if platform != "android":
            return
        perms = [Permission.INTERNET, Permission.ACCESS_NETWORK_STATE]
        sdk_int = BuildVersion.SDK_INT
        if sdk_int >= 33:
            perms.append("android.permission.READ_MEDIA_IMAGES")
        else:
            perms.append(Permission.READ_EXTERNAL_STORAGE)
            if sdk_int <= 28:
                perms.append(Permission.WRITE_EXTERNAL_STORAGE)
        request_permissions(perms)

    def _build_model_loader_card(self):
        card = MDCard(
            orientation="vertical",
            padding=dp(14),
            spacing=dp(8),
            radius=[dp(16)],
            md_bg_color=(0.10, 0.098, 0.145, 1),
            size_hint_y=None,
            adaptive_height=True,
        )
        card.add_widget(
            MDLabel(
                text="OFFLINE AI MODEL (.GGUF)",
                font_style="Caption",
                bold=True,
                theme_text_color="Custom",
                text_color=(0.88, 0.70, 0.42, 1),
                adaptive_height=True,
            )
        )
        initial_model_text = "No .gguf model loaded (e.g., Dress_Editor_Mobile_Q4_0.gguf)"
        if self.model_path and os.path.isfile(self.model_path):
            size_gb = os.path.getsize(self.model_path) / (1024.0 ** 3)
            initial_model_text = f"Loaded: {os.path.basename(self.model_path)} ({size_gb:.2f} GB)"

        self.model_status_label = MDLabel(
            text=initial_model_text,
            font_style="Body2",
            theme_text_color="Custom",
            text_color=(0.85, 0.85, 0.90, 1),
            adaptive_height=True,
        )
        card.add_widget(self.model_status_label)

        self.model_progress = MDProgressBar(
            value=0,
            color=(0.88, 0.70, 0.42, 1),
            size_hint_y=None,
            height=dp(4),
            opacity=0,
        )
        card.add_widget(self.model_progress)

        self.load_model_btn = MDFillRoundFlatIconButton(
            icon="brain",
            text="Load Local .GGUF Model",
            md_bg_color=(0.45, 0.34, 0.88, 1),
            on_release=lambda *_: self.pick_gguf_model(),
        )
        card.add_widget(self.load_model_btn)
        return card

    def _build_workspace_card(self):
        card = MDCard(
            orientation="vertical",
            padding=dp(14),
            spacing=dp(12),
            radius=[dp(16)],
            md_bg_color=(0.10, 0.098, 0.145, 1),
            size_hint_y=None,
            adaptive_height=True,
        )

        # Mode Switcher Tabs at top of workspace
        tabs_row = MDBoxLayout(
            orientation="horizontal",
            spacing=dp(8),
            size_hint_y=None,
            height=dp(44),
        )
        self.tab_img2img_btn = MDRaisedButton(
            text="Image to Image",
            size_hint=(0.5, 1),
            elevation=0,
            on_release=lambda *_: self.set_generation_mode("img2img"),
        )
        self.tab_txt2img_btn = MDRaisedButton(
            text="Text to Image",
            size_hint=(0.5, 1),
            elevation=0,
            on_release=lambda *_: self.set_generation_mode("txt2img"),
        )
        tabs_row.add_widget(self.tab_img2img_btn)
        tabs_row.add_widget(self.tab_txt2img_btn)
        card.add_widget(tabs_row)

        self.workspace_body = MDBoxLayout(
            orientation="vertical",
            spacing=dp(12),
            size_hint_y=None,
            adaptive_height=True,
        )
        card.add_widget(self.workspace_body)
        return card

    def set_generation_mode(self, mode):
        if mode == self.generation_mode:
            return
        if hasattr(self, "prompt_input") and self.prompt_input is not None:
            self.prompt_text_value = self.prompt_input.text or ""
            self._save_session_state()
        self.generation_mode = mode
        self._refresh_workspace_mode()
        self._refresh_output_viewer()

    def _build_image_slot_box(self, title, image_path, on_pick, on_clear, button_text):
        panel = MDCard(
            orientation="vertical",
            padding=dp(8),
            spacing=dp(6),
            radius=[dp(12)],
            md_bg_color=(0.07, 0.07, 0.10, 1),
            size_hint_x=0.5,
        )
        panel.add_widget(
            MDLabel(
                text=title,
                font_style="Subtitle2",
                bold=True,
                halign="center",
                adaptive_height=True,
            )
        )

        preview_container = FloatLayout()
        img_widget = Image(
            source=image_path if (image_path and os.path.isfile(image_path)) else "",
            allow_stretch=True,
            keep_ratio=True,
            size_hint=(1, 1),
            pos_hint={"x": 0, "y": 0},
        )
        preview_container.add_widget(img_widget)

        has_image = bool(image_path and os.path.isfile(image_path))
        clear_btn = MDIconButton(
            icon="close-circle",
            theme_text_color="Custom",
            text_color=(1.0, 0.42, 0.48, 1),
            md_bg_color=(0.08, 0.08, 0.12, 0.85),
            pos_hint={"right": 0.98, "top": 0.98},
            opacity=1 if has_image else 0,
            disabled=not has_image,
            on_release=lambda *_: on_clear(),
        )
        preview_container.add_widget(clear_btn)
        panel.add_widget(preview_container)

        action_btn = MDRaisedButton(
            text=button_text,
            pos_hint={"center_x": 0.5},
            md_bg_color=(0.20, 0.20, 0.28, 1),
            on_release=lambda *_: on_pick(),
        )
        panel.add_widget(action_btn)

        return panel, img_widget, clear_btn

    def _refresh_workspace_mode(self):
        is_img2img = self.generation_mode == "img2img"

        self.tab_img2img_btn.md_bg_color = (0.49, 0.36, 0.95, 1) if is_img2img else (0.16, 0.15, 0.22, 1)
        self.tab_txt2img_btn.md_bg_color = (0.49, 0.36, 0.95, 1) if not is_img2img else (0.16, 0.15, 0.22, 1)

        self.workspace_body.clear_widgets()

        if is_img2img:
            # 1. Side-by-Side Image Boxes: Left = Real Image, Right = Style / Dress Image
            two_col = MDBoxLayout(
                orientation="horizontal",
                spacing=dp(10),
                size_hint_y=None,
                height=dp(235),
            )

            left_panel, self.real_preview, self.real_clear_btn = self._build_image_slot_box(
                title="Real Image",
                image_path=self.real_image_path,
                on_pick=lambda: self.pick_gallery_image("real"),
                on_clear=self.clear_real_image,
                button_text="Upload Photo",
            )
            right_panel, self.style_preview, self.style_clear_btn = self._build_image_slot_box(
                title="Style / Dress Image",
                image_path=self.style_image_path,
                on_pick=lambda: self.pick_gallery_image("style"),
                on_clear=self.clear_style_image,
                button_text="Upload Dress",
            )

            two_col.add_widget(left_panel)
            two_col.add_widget(right_panel)
            self.workspace_body.add_widget(two_col)

            # Edit / Dress Prompt cleanly below the side-by-side image boxes
            self.workspace_body.add_widget(
                MDLabel(
                    text="Edit / Dress Prompt",
                    font_style="Subtitle2",
                    bold=True,
                    theme_text_color="Custom",
                    text_color=(0.88, 0.70, 0.42, 1),
                    adaptive_height=True,
                )
            )
            self.prompt_input = MDTextField(
                text=self.prompt_text_value,
                hint_text="Describe dress/style edits for the uploaded Real Image...",
                mode="rectangle",
                multiline=True,
                size_hint_x=1,
                size_hint_y=None,
                height=dp(110),
            )
            self.prompt_input.bind(text=self._on_prompt_text_changed)
            self.workspace_body.add_widget(self.prompt_input)
        else:
            # Text-to-Image Mode Layout: Hide image boxes, full-width prompt + Aspect Ratios
            self.workspace_body.add_widget(
                MDLabel(
                    text="Text-to-Image Prompt",
                    font_style="Subtitle2",
                    bold=True,
                    theme_text_color="Custom",
                    text_color=(0.88, 0.70, 0.42, 1),
                    adaptive_height=True,
                )
            )
            self.prompt_input = MDTextField(
                text=self.prompt_text_value,
                hint_text="Generate a brand new fashion/dress image from scratch using only text...",
                mode="rectangle",
                multiline=True,
                size_hint_x=1,
                size_hint_y=None,
                height=dp(150),
            )
            self.prompt_input.bind(text=self._on_prompt_text_changed)
            self.workspace_body.add_widget(self.prompt_input)

            self.workspace_body.add_widget(
                MDLabel(
                    text="Aspect Ratio",
                    font_style="Caption",
                    bold=True,
                    theme_text_color="Secondary",
                    adaptive_height=True,
                )
            )
            ratio_row = MDBoxLayout(
                orientation="horizontal",
                spacing=dp(8),
                size_hint_y=None,
                height=dp(42),
            )
            self.ratio_buttons = {}
            for ratio_key in ("1:1", "3:4", "9:16"):
                is_selected = self.selected_aspect_ratio == ratio_key
                w, h = ASPECT_RATIOS[ratio_key]
                btn = MDRaisedButton(
                    text=f"{ratio_key} ({w}x{h})",
                    size_hint=(1 / 3.0, 1),
                    elevation=0,
                    md_bg_color=(0.82, 0.63, 0.35, 1) if is_selected else (0.16, 0.15, 0.22, 1),
                    text_color=(0.06, 0.06, 0.09, 1) if is_selected else (0.92, 0.92, 0.96, 1),
                    on_release=lambda _b, rk=ratio_key: self.select_aspect_ratio(rk),
                )
                self.ratio_buttons[ratio_key] = btn
                ratio_row.add_widget(btn)
            self.workspace_body.add_widget(ratio_row)

    def _on_prompt_text_changed(self, _instance, value):
        self.prompt_text_value = value
        self._save_session_state()

    def clear_real_image(self):
        self.real_image_path = ""
        if hasattr(self, "real_preview") and self.real_preview:
            self.real_preview.source = ""
            self.real_preview.reload()
        if hasattr(self, "real_clear_btn") and self.real_clear_btn:
            self.real_clear_btn.opacity = 0
            self.real_clear_btn.disabled = True
        self.slider_view.before_source = ""
        self._save_session_state()
        toast("Real Image cleared")

    def clear_style_image(self):
        self.style_image_path = ""
        if hasattr(self, "style_preview") and self.style_preview:
            self.style_preview.source = ""
            self.style_preview.reload()
        if hasattr(self, "style_clear_btn") and self.style_clear_btn:
            self.style_clear_btn.opacity = 0
            self.style_clear_btn.disabled = True
        self._save_session_state()
        toast("Style / Dress Image cleared")

    def select_aspect_ratio(self, ratio_key):
        self.selected_aspect_ratio = ratio_key
        if hasattr(self, "ratio_buttons"):
            for rk, btn in self.ratio_buttons.items():
                is_selected = rk == ratio_key
                btn.md_bg_color = (0.82, 0.63, 0.35, 1) if is_selected else (0.16, 0.15, 0.22, 1)
                btn.text_color = (0.06, 0.06, 0.09, 1) if is_selected else (0.92, 0.92, 0.96, 1)

    def _build_downloader_card(self):
        card = MDCard(
            orientation="vertical",
            padding=dp(14),
            spacing=dp(10),
            radius=[dp(16)],
            md_bg_color=(0.10, 0.098, 0.145, 1),
            size_hint_y=None,
            adaptive_height=True,
        )
        card.add_widget(
            MDLabel(
                text="INTERNET STYLE DOWNLOADER",
                font_style="Caption",
                bold=True,
                theme_text_color="Custom",
                text_color=(0.88, 0.70, 0.42, 1),
                adaptive_height=True,
            )
        )
        row = MDBoxLayout(orientation="horizontal", spacing=dp(8), adaptive_height=True)
        self.url_input = MDTextField(
            hint_text="Paste dress/style image URL (https://...)",
            mode="rectangle",
            size_hint_x=0.72,
        )
        self.download_style_btn = MDFillRoundFlatIconButton(
            icon="cloud-download",
            text="Fetch",
            size_hint_x=0.28,
            md_bg_color=(0.82, 0.63, 0.35, 1),
            text_color=(0.06, 0.06, 0.09, 1),
            on_release=lambda *_: self.fetch_style_from_url(),
        )
        row.add_widget(self.url_input)
        row.add_widget(self.download_style_btn)
        card.add_widget(row)

        self.downloader_status = MDLabel(
            text="Downloaded dress images auto-load into the Right Style / Dress Image box.",
            font_style="Caption",
            theme_text_color="Secondary",
            adaptive_height=True,
        )
        card.add_widget(self.downloader_status)
        return card

    def _build_generate_section(self):
        box = MDBoxLayout(orientation="vertical", spacing=dp(8), adaptive_height=True)
        self.generate_btn = MDFillRoundFlatIconButton(
            icon="auto-fix",
            text="Generate Offline",
            pos_hint={"center_x": 0.5},
            size_hint_x=1.0,
            md_bg_color=(0.49, 0.36, 0.95, 1),
            on_release=lambda *_: self.run_offline_inference(),
        )
        box.add_widget(self.generate_btn)

        self.inference_progress = MDProgressBar(
            value=0,
            color=(0.49, 0.36, 0.95, 1),
            size_hint_y=None,
            height=dp(5),
            opacity=0,
        )
        box.add_widget(self.inference_progress)

        self.inference_status_label = MDLabel(
            text="Ready — arm64-v8a engine: bin/libsd_arm64.so",
            font_style="Caption",
            halign="center",
            theme_text_color="Secondary",
            adaptive_height=True,
        )
        box.add_widget(self.inference_status_label)
        return box

    def _build_output_card(self):
        card = MDCard(
            orientation="vertical",
            padding=dp(14),
            spacing=dp(10),
            radius=[dp(16)],
            md_bg_color=(0.10, 0.098, 0.145, 1),
            size_hint_y=None,
            adaptive_height=True,
        )
        self.output_title_label = MDLabel(
            text="BEFORE / AFTER COMPARISON SLIDER",
            font_style="Caption",
            bold=True,
            theme_text_color="Custom",
            text_color=(0.88, 0.70, 0.42, 1),
            adaptive_height=True,
        )
        card.add_widget(self.output_title_label)

        self.output_container = MDBoxLayout(
            orientation="vertical",
            size_hint_y=None,
            height=dp(300),
        )
        self.slider_view = BeforeAfterSlider()
        self.standard_preview = Image(
            source="",
            allow_stretch=True,
            keep_ratio=True,
            size_hint=(1, 1),
        )
        card.add_widget(self.output_container)

        self.output_hint_label = MDLabel(
            text="Drag horizontally across the preview to compare original vs generated output.",
            font_style="Caption",
            halign="center",
            theme_text_color="Secondary",
            adaptive_height=True,
        )
        card.add_widget(self.output_hint_label)
        return card

    def _refresh_output_viewer(self):
        self.output_container.clear_widgets()
        show_slider = self.generation_mode == "img2img"
        if show_slider:
            self.output_title_label.text = "BEFORE / AFTER COMPARISON SLIDER (IMG2IMG)"
            self.output_hint_label.text = (
                "Drag horizontally across the preview to compare Real Image vs generated output."
            )
            self.slider_view.before_source = self.real_image_path
            self.slider_view.after_source = (
                self.generated_image_path if self.last_generation_mode == "img2img" else ""
            )
            self.output_container.add_widget(self.slider_view)
        else:
            self.output_title_label.text = "GENERATED OUTPUT PREVIEW (TXT2IMG)"
            self.output_hint_label.text = (
                "Generated image preview from your text prompt and aspect ratio."
            )
            self.standard_preview.source = (
                self.generated_image_path if self.last_generation_mode == "txt2img" else ""
            )
            if self.standard_preview.source:
                self.standard_preview.reload()
            self.output_container.add_widget(self.standard_preview)

    def _build_export_section(self):
        box = MDBoxLayout(orientation="vertical", spacing=dp(6), adaptive_height=True)
        self.export_btn = MDFillRoundFlatIconButton(
            icon="download",
            text="Download Generated Image",
            pos_hint={"center_x": 0.5},
            size_hint_x=1.0,
            md_bg_color=(0.18, 0.65, 0.48, 1),
            on_release=lambda *_: self.export_generated_image(),
        )
        box.add_widget(self.export_btn)
        self.export_status_label = MDLabel(
            text="Saves PNG to Download/AI_Style_Studio & Pictures/AI_Style_Studio",
            font_style="Caption",
            halign="center",
            theme_text_color="Secondary",
            adaptive_height=True,
        )
        box.add_widget(self.export_status_label)
        return box

    # ------------------------------------------------------------------
    # File / Photo Picking
    # ------------------------------------------------------------------
    def pick_gguf_model(self):
        if platform == "android":
            intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
            intent.addCategory(Intent.CATEGORY_OPENABLE)
            intent.setType("*/*")
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            mActivity.startActivityForResult(intent, REQ_PICK_MODEL)
        else:
            self._open_desktop_file_manager("model", ext=[".gguf"])

    def pick_gallery_image(self, target):
        if platform == "android":
            intent = Intent(Intent.ACTION_GET_CONTENT)
            intent.setType("image/*")
            intent.addCategory(Intent.CATEGORY_OPENABLE)
            req_code = REQ_PICK_REAL_IMAGE if target == "real" else REQ_PICK_STYLE_IMAGE
            mActivity.startActivityForResult(Intent.createChooser(intent, "Select Image"), req_code)
        else:
            self._open_desktop_file_manager(target, ext=[".png", ".jpg", ".jpeg", ".webp"])

    def _open_desktop_file_manager(self, target, ext=None):
        self._active_picker_target = target
        if self._file_manager is None:
            self._file_manager = MDFileManager(
                exit_manager=self._close_file_manager,
                select_path=self._on_desktop_file_selected,
            )
        self._file_manager.ext = ext or []
        self._file_manager.show(os.path.expanduser("~"))

    def _close_file_manager(self, *_args):
        if self._file_manager:
            self._file_manager.close()

    def _on_desktop_file_selected(self, path):
        self._close_file_manager()
        if not os.path.isfile(path):
            return
        if self._active_picker_target == "model":
            self._set_loaded_model(path)
        elif self._active_picker_target == "real":
            self._set_real_image(path)
        elif self._active_picker_target == "style":
            self._set_style_image(path)

    def _on_android_activity_result(self, request_code, result_code, intent):
        RESULT_OK = -1
        if result_code != RESULT_OK or intent is None:
            return
        uri = intent.getData()
        if uri is None:
            return

        if request_code == REQ_PICK_MODEL:
            threading.Thread(target=self._import_android_model_uri, args=(uri,), daemon=True).start()
        elif request_code in (REQ_PICK_REAL_IMAGE, REQ_PICK_STYLE_IMAGE):
            target = "real" if request_code == REQ_PICK_REAL_IMAGE else "style"
            threading.Thread(
                target=self._import_android_image_uri, args=(uri, target), daemon=True
            ).start()

    def _get_uri_display_name_and_size(self, uri):
        resolver = mActivity.getContentResolver()
        cursor = resolver.query(uri, None, None, None, None)
        name = "selected_file"
        size = -1
        if cursor is not None:
            try:
                if cursor.moveToFirst():
                    name_idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    size_idx = cursor.getColumnIndex(OpenableColumns.SIZE)
                    if name_idx >= 0:
                        name = cursor.getString(name_idx) or name
                    if size_idx >= 0 and not cursor.isNull(size_idx):
                        size = cursor.getLong(size_idx)
            finally:
                cursor.close()
        return name, size

    def _import_android_model_uri(self, uri):
        try:
            name, total_size = self._get_uri_display_name_and_size(uri)
            if not name.lower().endswith(".gguf"):
                Clock.schedule_once(lambda *_: toast("Please select a valid .gguf model file"))
                return

            try:
                mActivity.getContentResolver().takePersistableUriPermission(
                    uri, Intent.FLAG_GRANT_READ_URI_PERMISSION
                )
            except Exception:
                pass

            dest_path = self.models_dir / name
            Clock.schedule_once(lambda *_: self._show_model_loading_ui(name))

            resolver = mActivity.getContentResolver()
            stream = resolver.openInputStream(uri)
            if stream is None:
                raise RuntimeError("Unable to open selected .gguf stream")

            copied = 0
            buf_size = 4 * 1024 * 1024
            j_buf = bytearray(buf_size)
            try:
                with open(dest_path, "wb") as f_out:
                    while True:
                        n = stream.read(j_buf)
                        if n == -1 or n == 0:
                            break
                        f_out.write(bytes(j_buf[:n]))
                        copied += n
                        if total_size > 0:
                            pct = min(100.0, (copied / float(total_size)) * 100.0)
                            Clock.schedule_once(lambda _dt, p=pct: setattr(self.model_progress, "value", p))
            finally:
                stream.close()

            Clock.schedule_once(lambda *_: self._set_loaded_model(str(dest_path)))
        except Exception as exc:
            Clock.schedule_once(lambda *_: self._on_model_load_error(str(exc)))

    def _show_model_loading_ui(self, filename):
        self.model_progress.opacity = 1
        self.model_progress.value = 0
        self.model_status_label.text = f"Indexing {filename} into local workspace..."

    def _on_model_load_error(self, message):
        self.model_progress.opacity = 0
        self.model_status_label.text = f"Model load failed: {message}"
        toast(f"Model error: {message}")

    def _set_loaded_model(self, path):
        self.model_path = path
        size_gb = os.path.getsize(path) / (1024.0 ** 3)
        name = os.path.basename(path)
        self.model_display_name = name
        self.model_progress.opacity = 0
        self.model_status_label.text = f"Loaded: {name} ({size_gb:.2f} GB)"
        self._save_session_state()
        toast(f"Model ready: {name}")

    def _import_android_image_uri(self, uri, target):
        try:
            name, _ = self._get_uri_display_name_and_size(uri)
            ext = os.path.splitext(name)[1] or ".png"
            dest_name = f"{target}_{int(time.time())}{ext}"
            dest_path = self.inputs_dir / dest_name
            resolver = mActivity.getContentResolver()
            stream = resolver.openInputStream(uri)
            buf = bytearray(262144)
            try:
                with open(dest_path, "wb") as f_out:
                    while True:
                        n = stream.read(buf)
                        if n == -1 or n == 0:
                            break
                        f_out.write(bytes(buf[:n]))
            finally:
                stream.close()

            if target == "real":
                Clock.schedule_once(lambda *_: self._set_real_image(str(dest_path)))
            else:
                Clock.schedule_once(lambda *_: self._set_style_image(str(dest_path)))
        except Exception as exc:
            Clock.schedule_once(lambda *_: toast(f"Image import failed: {exc}"))

    def _set_real_image(self, path):
        self.real_image_path = path
        if hasattr(self, "real_preview") and self.real_preview:
            self.real_preview.source = path
            self.real_preview.reload()
        if hasattr(self, "real_clear_btn") and self.real_clear_btn:
            self.real_clear_btn.opacity = 1
            self.real_clear_btn.disabled = False
        self.slider_view.before_source = path
        self._save_session_state()

    def _set_style_image(self, path):
        self.style_image_path = path
        if hasattr(self, "style_preview") and self.style_preview:
            self.style_preview.source = path
            self.style_preview.reload()
        if hasattr(self, "style_clear_btn") and self.style_clear_btn:
            self.style_clear_btn.opacity = 1
            self.style_clear_btn.disabled = False
        self._save_session_state()

    # ------------------------------------------------------------------
    # Internet Style Downloader
    # ------------------------------------------------------------------
    def fetch_style_from_url(self):
        url = (self.url_input.text or "").strip()
        if not url.startswith(("http://", "https://")):
            toast("Enter a valid http:// or https:// image URL")
            return
        if self.is_downloading:
            return
        self.is_downloading = True
        self.download_style_btn.disabled = True
        self.downloader_status.text = "Downloading style reference..."
        threading.Thread(target=self._download_style_worker, args=(url,), daemon=True).start()

    def _download_style_worker(self, url):
        try:
            resp = requests.get(
                url,
                timeout=20,
                headers={"User-Agent": "AIStyleDressStudio/1.0"},
                stream=True,
            )
            resp.raise_for_status()
            parsed = urllib.parse.urlparse(url)
            raw_name = os.path.basename(parsed.path) or f"style_{int(time.time())}.png"
            clean_name = re.sub(r"[^a-zA-Z0-9._-]", "_", raw_name)
            if not clean_name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                clean_name += ".jpg"
            dest_path = self.styles_dir / f"{int(time.time())}_{clean_name}"

            with open(dest_path, "wb") as f_out:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f_out.write(chunk)

            with PILImage.open(dest_path) as img:
                img.verify()

            Clock.schedule_once(lambda *_: self._on_style_downloaded(str(dest_path)))
        except Exception as exc:
            Clock.schedule_once(lambda *_: self._on_style_download_error(str(exc)))

    def _on_style_downloaded(self, path):
        self.is_downloading = False
        self.download_style_btn.disabled = False
        self._set_style_image(path)
        self.downloader_status.text = f"Saved & loaded into Style / Dress Image: {os.path.basename(path)}"
        toast("Dress/style image loaded into Right Box")

    def _on_style_download_error(self, message):
        self.is_downloading = False
        self.download_style_btn.disabled = False
        self.downloader_status.text = f"Download error: {message}"
        toast(f"Download failed: {message}")

    # ------------------------------------------------------------------
    # Offline Inference Engine Execution (img2img & txt2img)
    # ------------------------------------------------------------------
    def _resolve_sd_binary_path(self):
        candidates = []
        if platform == "android":
            native_dir = mActivity.getApplicationInfo().nativeLibraryDir
            candidates.append(os.path.join(native_dir, "libsd_arm64.so"))
        app_dir = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(app_dir, "bin", "libsd_arm64.so"))
        candidates.append(os.path.join(self.user_data_dir, "bin", "libsd_arm64.so"))
        for candidate in candidates:
            if os.path.isfile(candidate):
                return candidate
        return None

    def run_offline_inference(self):
        if self.is_generating:
            return
        if not self.model_path or not os.path.isfile(self.model_path):
            toast("Load a local .gguf model first (e.g. Dress_Editor_Mobile_Q4_0.gguf)")
            return

        mode = self.generation_mode
        prompt_text = (self.prompt_input.text if hasattr(self, "prompt_input") else self.prompt_text_value).strip()

        if mode == "img2img":
            if not self.real_image_path or not os.path.isfile(self.real_image_path):
                toast("Upload a Real Image on the left first")
                return
            if not prompt_text and not self.style_image_path:
                toast("Enter an Edit / Dress Prompt or upload a Style / Dress Image")
                return
        else:
            if not prompt_text:
                toast("Enter a Text-to-Image prompt first")
                return

        sd_bin = self._resolve_sd_binary_path()
        if sd_bin is None:
            self.inference_status_label.text = (
                "Missing native binary: bin/libsd_arm64.so (compiled from stable-diffusion.cpp)"
            )
            toast("libsd_arm64.so not found in nativeLibraryDir or bin/")
            return

        self.is_generating = True
        self.generate_btn.disabled = True
        self.inference_progress.opacity = 1
        self.inference_progress.value = 10
        self.inference_status_label.text = f"Running {mode} via stable-diffusion.cpp (arm64-v8a)..."

        output_path = str(self.outputs_dir / f"{mode}_{int(time.time())}.png")
        width, height = ASPECT_RATIOS.get(self.selected_aspect_ratio, (512, 512))
        threading.Thread(
            target=self._inference_worker,
            args=(
                sd_bin,
                mode,
                self.model_path,
                self.real_image_path,
                self.style_image_path,
                prompt_text,
                width,
                height,
                output_path,
            ),
            daemon=True,
        ).start()

    def _inference_worker(
        self, sd_bin, mode, model_path, real_path, style_path, prompt_text, width, height, output_path
    ):
        try:
            try:
                os.chmod(sd_bin, 0o755)
            except Exception:
                pass

            if mode == "img2img":
                cmd = [
                    sd_bin,
                    "-m",
                    model_path,
                    "-i",
                    real_path,
                    "-p",
                    prompt_text or "high fashion tailored outfit transfer, photorealistic",
                    "--strength",
                    "0.60",
                    "--steps",
                    "20",
                    "--cfg-scale",
                    "7.0",
                    "-o",
                    output_path,
                ]
                if style_path and os.path.isfile(style_path):
                    cmd.extend(["--control-image", style_path])
            else:
                cmd = [
                    sd_bin,
                    "-m",
                    model_path,
                    "-p",
                    prompt_text,
                    "-W",
                    str(width),
                    "-H",
                    str(height),
                    "--steps",
                    "20",
                    "--cfg-scale",
                    "7.0",
                    "-o",
                    output_path,
                ]

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )

            step_re = re.compile(r"(\d+)\s*/\s*(\d+)")
            if proc.stdout:
                for line in proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    match = step_re.search(line)
                    if match:
                        cur, total = int(match.group(1)), max(1, int(match.group(2)))
                        pct = min(98.0, (cur / float(total)) * 100.0)
                        Clock.schedule_once(
                            lambda _dt, p=pct, msg=line: self._update_inference_progress(p, msg)
                        )
                    else:
                        Clock.schedule_once(
                            lambda _dt, msg=line: setattr(self.inference_status_label, "text", msg[:90])
                        )

            ret = proc.wait()
            if ret != 0 or not os.path.isfile(output_path):
                raise RuntimeError(f"Engine exited with code {ret}")

            Clock.schedule_once(lambda *_: self._on_inference_success(mode, output_path))
        except Exception as exc:
            Clock.schedule_once(lambda *_: self._on_inference_error(str(exc)))

    def _update_inference_progress(self, pct, msg):
        self.inference_progress.value = pct
        self.inference_status_label.text = msg[:90]

    def _on_inference_success(self, mode, output_path):
        self.is_generating = False
        self.generate_btn.disabled = False
        self.inference_progress.value = 100
        self.inference_progress.opacity = 0
        self.generated_image_path = output_path
        self.last_generation_mode = mode
        # Note: real_image_path, style_image_path, and prompt_text_value remain persistently selected
        self._refresh_output_viewer()
        self.inference_status_label.text = f"Generated ({mode}): {os.path.basename(output_path)}"
        toast("Generation complete!")

    def _on_inference_error(self, message):
        self.is_generating = False
        self.generate_btn.disabled = False
        self.inference_progress.opacity = 0
        self.inference_status_label.text = f"Inference failed: {message}"
        toast(f"Inference error: {message}")

    # ------------------------------------------------------------------
    # One-Click Download & Gallery Export
    # ------------------------------------------------------------------
    def export_generated_image(self):
        if not self.generated_image_path or not os.path.isfile(self.generated_image_path):
            toast("Generate an image first before saving")
            return
        threading.Thread(
            target=self._export_worker,
            args=(self.generated_image_path,),
            daemon=True,
        ).start()

    def _export_worker(self, src_path):
        try:
            filename = f"AI_Style_Studio_{int(time.time())}.png"
            with PILImage.open(src_path) as img:
                rgb_img = img.convert("RGBA")
                tmp_png = self.outputs_dir / filename
                rgb_img.save(tmp_png, format="PNG")

            if platform == "android":
                dl_path, pic_path = self._export_android_media_and_downloads(str(tmp_png), filename)
                saved_msg = f"Saved to:\n{dl_path}\n{pic_path}"
            else:
                dl_dir = Path.home() / "Downloads" / "AI_Style_Studio"
                pic_dir = Path.home() / "Pictures" / "AI_Style_Studio"
                dl_dir.mkdir(parents=True, exist_ok=True)
                pic_dir.mkdir(parents=True, exist_ok=True)
                dl_path = str(dl_dir / filename)
                pic_path = str(pic_dir / filename)
                shutil.copy2(tmp_png, dl_path)
                shutil.copy2(tmp_png, pic_path)
                saved_msg = f"Saved: {dl_path}"

            Clock.schedule_once(lambda *_: self._on_export_success(saved_msg))
        except Exception as exc:
            Clock.schedule_once(lambda *_: toast(f"Export failed: {exc}"))

    def _export_android_media_and_downloads(self, src_png_path, filename):
        with open(src_png_path, "rb") as f:
            png_bytes = f.read()

        sdk_int = BuildVersion.SDK_INT
        resolver = mActivity.getContentResolver()
        dl_display = f"/storage/emulated/0/Download/AI_Style_Studio/{filename}"
        pic_display = f"/storage/emulated/0/Pictures/AI_Style_Studio/{filename}"

        if sdk_int >= 29:
            dl_values = ContentValues()
            dl_values.put("_display_name", filename)
            dl_values.put("mime_type", "image/png")
            dl_values.put("relative_path", f"{Environment.DIRECTORY_DOWNLOADS}/AI_Style_Studio")
            dl_uri = resolver.insert(MediaStoreDownloads.EXTERNAL_CONTENT_URI, dl_values)
            if dl_uri is not None:
                out_stream = resolver.openOutputStream(dl_uri)
                out_stream.write(png_bytes)
                out_stream.flush()
                out_stream.close()

            pic_values = ContentValues()
            pic_values.put("_display_name", filename)
            pic_values.put("mime_type", "image/png")
            pic_values.put("relative_path", f"{Environment.DIRECTORY_PICTURES}/AI_Style_Studio")
            pic_uri = resolver.insert(MediaStoreImagesMedia.EXTERNAL_CONTENT_URI, pic_values)
            if pic_uri is not None:
                out_stream = resolver.openOutputStream(pic_uri)
                out_stream.write(png_bytes)
                out_stream.flush()
                out_stream.close()
        else:
            dl_dir = "/storage/emulated/0/Download/AI_Style_Studio"
            pic_dir = "/storage/emulated/0/Pictures/AI_Style_Studio"
            os.makedirs(dl_dir, exist_ok=True)
            os.makedirs(pic_dir, exist_ok=True)
            dl_display = os.path.join(dl_dir, filename)
            pic_display = os.path.join(pic_dir, filename)
            with open(dl_display, "wb") as f_dl:
                f_dl.write(png_bytes)
            with open(pic_display, "wb") as f_pic:
                f_pic.write(png_bytes)
            MediaScannerConnection.scanFile(
                mActivity, [dl_display, pic_display], ["image/png", "image/png"], None
            )

        return dl_display, pic_display

    def _on_export_success(self, saved_msg):
        self.export_status_label.text = saved_msg
        toast(saved_msg, length_long=True)


if __name__ == "__main__":
    AIStyleDressStudioApp().run()
