#!/usr/bin/env python3
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile

# Window shapes and mpv embedding need X11: on a Wayland desktop use XWayland.
os.environ['GDK_BACKEND'] = 'x11'
os.environ.pop('WAYLAND_DISPLAY', None)

import cairo
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkX11', '3.0')
from gi.repository import Gdk, GdkPixbuf, GdkX11, GLib, Gtk

__version__ = '1.1.1'

BASE = Path(__file__).resolve().parent
# A yt-dlp placed next to the script wins over the system one.
YTDLP = BASE / 'yt-dlp' if (BASE / 'yt-dlp').exists() else shutil.which('yt-dlp') or 'yt-dlp'
# yt-dlp needs a JavaScript runtime: Deno (also next to the script) or Node.js 22+.
DENO = str(BASE / 'deno') if (BASE / 'deno').exists() else shutil.which('deno')
JS_RUNTIME = f'deno:{DENO}' if DENO else 'node'
ICON = '/usr/share/icons/hicolor/scalable/apps/mpv.svg'
FRAME_IMAGE = BASE / 'neotech-frame.png'

_FADE_IN_STEP  = 0.10
_FADE_OUT_STEP = 0.055
_HOLD_MS       = 4000
_WIDTH         = 850

# All coordinates below are pixels of neotech-frame.png (1672x941).
CROP_X, CROP_Y, CROP_W, CROP_H = 22, 45, 1629, 857
OUTLINE = (
    (93, 45), (1598, 45), (1651, 98), (1651, 793), (1552, 893), (1165, 893),
    (1146, 902), (530, 902), (510, 893), (119, 893), (22, 793), (22, 115),
)
VIDEO = (
    (114, 82), (1473, 82), (1537, 148), (1617, 148), (1617, 738), (1562, 791),
    (1142, 791), (1128, 779), (546, 779), (534, 791), (105, 791), (56, 741),
    (56, 141),
)
BUTTONS = {
    'close': (1486, 58, 1632, 136),
    'prev':  (560, 795, 745, 885),
    'pause': (745, 795, 930, 885),
    'next':  (930, 795, 1115, 885),
}
VIDEO_X, VIDEO_Y = min(x for x, _ in VIDEO), min(y for _, y in VIDEO)
VIDEO_R, VIDEO_B = max(x for x, _ in VIDEO), max(y for _, y in VIDEO)


class RoundedPlayer(Gtk.Window):
    def __init__(self, mpv_options=()):
        super().__init__(title='Playlist YouTube - Senza pubblicità')
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_workarea()
        self.base_width = min(_WIDTH, area.width)
        self.base_height = round(self.base_width * CROP_H / CROP_W)
        self.set_default_size(self.base_width, self.base_height)
        self.set_decorated(False)
        self.fullscreened = False
        self.move(898, 140)

        self.image = GdkPixbuf.Pixbuf.new_from_file(str(FRAME_IMAGE))
        self.paused = False

        css = Gtk.CssProvider()
        css.load_from_data(b'.technology-window, .video { background-color: #000; }')
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.get_style_context().add_class('technology-window')

        overlay = Gtk.Overlay()
        self.frame = Gtk.DrawingArea()
        self.frame.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.frame.connect('draw', self.draw_frame)
        self.frame.connect('button-press-event', self.frame_pressed)
        self.frame.connect('motion-notify-event', self.frame_motion)
        overlay.add(self.frame)
        video = Gtk.DrawingArea()
        video.get_style_context().add_class('video')
        video.set_can_focus(True)
        video.connect('size-allocate', self.update_video_shape)
        overlay.add_overlay(video)
        self.add(overlay)

        self.video = video
        self.mpv_options = mpv_options
        if Path(ICON).exists():
            self.set_icon_from_file(ICON)
        self.process = None
        self.closing = False
        self.runtime = tempfile.TemporaryDirectory(prefix='playlist-mpv-')
        self.socket_path = str(Path(self.runtime.name) / 'mpv.sock')
        self.connect('key-press-event', self.key_pressed)
        self.connect('destroy', self.shutdown)
        self.connect('window-state-event', self.window_state)

        self._title_win, self._title_label = self._build_title_popup()
        self._fade_phase = 'idle'
        self._title_timer_id = None

        self.layout_video()
        self.show_all()
        self.update_shapes()
        self.video.grab_focus()
        GLib.idle_add(self.start_player)

    # ------------------------------------------------------------------ frame geometry

    def scale_factors(self):
        return self.base_width / CROP_W, self.base_height / CROP_H

    def polygon_region(self, points, origin_x, origin_y, width, height):
        sx, sy = self.scale_factors()
        surface = cairo.ImageSurface(cairo.FORMAT_A1, width, height)
        cr = cairo.Context(surface)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for x, y in points:
            cr.line_to((x - origin_x) * sx, (y - origin_y) * sy)
        cr.close_path()
        cr.fill()
        surface.flush()
        return Gdk.cairo_region_create_from_surface(surface)

    def layout_video(self):
        sx, sy = self.scale_factors()
        margins = (0, 0, 0, 0)
        if not self.fullscreened:
            margins = (
                round((VIDEO_X - CROP_X) * sx), round((VIDEO_Y - CROP_Y) * sy),
                round((CROP_X + CROP_W - VIDEO_R) * sx), round((CROP_Y + CROP_H - VIDEO_B) * sy),
            )
        video = self.video
        video.set_margin_start(margins[0])
        video.set_margin_top(margins[1])
        video.set_margin_end(margins[2])
        video.set_margin_bottom(margins[3])

    def update_shapes(self):
        window = self.get_window()
        if window is None:
            return
        region = None
        if not self.fullscreened:
            region = self.polygon_region(OUTLINE, CROP_X, CROP_Y, self.base_width, self.base_height)
        window.shape_combine_region(region, 0, 0)
        width, height = self.get_size()
        window.input_shape_combine_region(
            region or cairo.Region(cairo.RectangleInt(0, 0, max(width, 4096), max(height, 4096))), 0, 0)
        self.update_video_shape(self.video, self.video.get_allocation())

    def update_video_shape(self, widget, allocation):
        window = widget.get_window()
        if window is None:
            return
        region = None
        if not self.fullscreened:
            region = self.polygon_region(VIDEO, VIDEO_X, VIDEO_Y, allocation.width, allocation.height)
        window.ensure_native()
        window.shape_combine_region(region, 0, 0)
        # Gtk.Overlay adds an intermediate native window: clip it too, or it covers the frame.
        parent = window.get_parent()
        if parent is not None and parent != self.get_window():
            parent.ensure_native()
            parent.shape_combine_region(region, 0, 0)

    def draw_frame(self, _widget, cr):
        if self.fullscreened:
            cr.set_source_rgb(0, 0, 0)
            cr.paint()
            return False
        sx, sy = self.scale_factors()
        cr.scale(sx, sy)
        cr.translate(-CROP_X, -CROP_Y)
        Gdk.cairo_set_source_pixbuf(cr, self.image, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint()
        if self.paused:
            # Replace the pause bars with a play triangle, using the clean panel beside them.
            cr.save()
            cr.rectangle(812, 808, 54, 66)
            cr.clip()
            Gdk.cairo_set_source_pixbuf(cr, self.image, 56, 0)
            cr.paint()
            cr.restore()
            cr.set_source_rgb(0.97, 0.97, 0.97)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.set_line_width(5)
            cr.move_to(821, 818)
            cr.line_to(860, 840.5)
            cr.line_to(821, 863)
            cr.close_path()
            cr.fill_preserve()
            cr.stroke()
        return False

    def button_at(self, x, y):
        if self.fullscreened:
            return None
        sx, sy = self.scale_factors()
        x, y = x / sx + CROP_X, y / sy + CROP_Y
        for name, (left, top, right, bottom) in BUTTONS.items():
            if left <= x < right and top <= y < bottom:
                return name
        return None

    def frame_pressed(self, _widget, event):
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS or self.fullscreened:
            return False
        name = self.button_at(event.x, event.y)
        if name == 'close':
            self.close()
        elif name == 'prev':
            self.command('playlist-prev', 'weak')
        elif name == 'next':
            self.command('playlist-next', 'weak')
        elif name == 'pause':
            self.command('cycle', 'pause')
            GLib.timeout_add(150, self._sync_pause_btn)
        else:
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        return True

    def frame_motion(self, widget, event):
        name = 'pointer' if self.button_at(event.x, event.y) else 'move'
        widget.get_window().set_cursor(Gdk.Cursor.new_from_name(widget.get_display(), name))
        return False

    def window_state(self, _widget, event):
        fullscreened = bool(event.new_window_state & Gdk.WindowState.FULLSCREEN)
        if fullscreened != self.fullscreened:
            self.fullscreened = fullscreened
            self.layout_video()
            self.update_shapes()
            self.frame.queue_draw()
        return False

    def toggle_fullscreen(self):
        if self.fullscreened:
            self.unfullscreen()
        else:
            self.fullscreen()

    # ------------------------------------------------------------------ title popup

    def _build_title_popup(self):
        win = self._make_overlay_win(self._draw_rounded_bg)
        label = Gtk.Label()
        label.set_padding(16, 8)
        css = Gtk.CssProvider()
        css.load_from_data(
            b'label { font-family: "NetSkyDiver Mono", Sans; font-size: 15px; '
            b'font-weight: bold; color: #e8f4ff; }'
        )
        label.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win.add(label)
        return win, label

    def _position_title_popup(self):
        self._title_win.show_all()
        self._title_win.hide()
        px, py = self.get_position()
        pw, ph = self.get_size()
        tw, th = self._title_win.get_size()
        self._title_win.move(px + (pw - tw) // 2, py + round(ph * 0.855) - th - 8)

    def show_title_fade(self, title):
        self._title_label.set_text(title)
        self._position_title_popup()
        if self._title_timer_id is not None:
            GLib.source_remove(self._title_timer_id)
            self._title_timer_id = None
        self._fade_phase = 'in'
        self._title_win.set_opacity(0.0)
        self._title_win.show()
        self._title_timer_id = GLib.timeout_add(40, self._tick_fade)

    def _tick_fade(self):
        if self._fade_phase == 'in':
            alpha = min(1.0, self._title_win.get_opacity() + _FADE_IN_STEP)
            self._title_win.set_opacity(alpha)
            if alpha >= 1.0:
                self._fade_phase = 'hold'
                self._title_timer_id = GLib.timeout_add(_HOLD_MS, self._begin_fade_out)
                return False
            return True
        elif self._fade_phase == 'out':
            alpha = max(0.0, self._title_win.get_opacity() - _FADE_OUT_STEP)
            self._title_win.set_opacity(alpha)
            if alpha <= 0.0:
                self._title_win.hide()
                self._fade_phase = 'idle'
                self._title_timer_id = None
                return False
            return True
        return False

    def _begin_fade_out(self):
        self._fade_phase = 'out'
        self._title_timer_id = GLib.timeout_add(40, self._tick_fade)
        return False

    # ------------------------------------------------------------------ shared helpers

    def _sync_pause_btn(self):
        paused = bool(self.command('get_property', 'pause'))
        if paused != self.paused:
            self.paused = paused
            self.frame.queue_draw()
        return False

    def _make_overlay_win(self, draw_cb):
        win = Gtk.Window(type=Gtk.WindowType.POPUP)
        win.set_decorated(False)
        win.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        win.set_keep_above(True)
        win.set_accept_focus(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        screen = win.get_screen()
        visual = screen.get_rgba_visual()
        if visual:
            win.set_visual(visual)
        win.set_app_paintable(True)
        win.connect('draw', draw_cb)
        return win

    def _draw_rounded_bg(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_source_rgba(0.03, 0.09, 0.18, 0.92)
        r = 12
        cr.arc(r,     r,     r, math.pi,         3 * math.pi / 2)
        cr.arc(w - r, r,     r, 3 * math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0,               math.pi / 2)
        cr.arc(r,     h - r, r, math.pi / 2,     math.pi)
        cr.close_path()
        cr.fill()
        return False

    # ------------------------------------------------------------------ player

    def start_player(self):
        xid = self.video.get_window().get_xid()
        args = [
            'mpv', '--force-window=yes', '--osc=no', '--osd-level=0',
            '--panscan=1', '--keepaspect=yes', '--video-unscaled=no',
            '--input-vo-keyboard=no', '--input-cursor=no', '--cursor-autohide=1000', f'--wid={xid}',
            f'--input-ipc-server={self.socket_path}', '--keep-open=yes', '--loop-playlist=inf',
            f'--script-opts=ytdl_hook-ytdl_path={YTDLP}',
            '--ytdl-format=bestvideo[height<=720][vcodec!^=av01]+bestaudio/bestvideo[height<=720]+bestaudio/best',
            f'--ytdl-raw-options=js-runtimes={JS_RUNTIME},remote-components=ejs:github',
            '--hwdec=auto-safe',
            '--video-sync=audio',
            '--scale=bilinear', '--dscale=bilinear',
            '--demuxer-max-bytes=50MiB', '--demuxer-max-back-bytes=5MiB',
            f'--playlist={BASE / "Best of.m3u"}',
            *self.mpv_options,
        ]
        self.process = subprocess.Popen(args)
        GLib.timeout_add(1000, self.refresh_title)
        return False

    def command(self, *args):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(0.15)
                conn.connect(self.socket_path)
                conn.sendall((json.dumps({'command': list(args), 'request_id': 1}) + '\n').encode())
                with conn.makefile('rb') as response:
                    for line in response:
                        message = json.loads(line)
                        if message.get('request_id') == 1:
                            return message.get('data')
        except (OSError, ValueError):
            return None

    def refresh_title(self):
        if self.process is None or self.process.poll() is not None:
            self.close()
            return False
        title = self.command('get_property', 'media-title')
        if title and title != self.get_title():
            self.set_title(title)
            self.show_title_fade(title)
        self._sync_pause_btn()
        return True

    # ------------------------------------------------------------------ keyboard

    def key_pressed(self, _widget, event):
        key = Gdk.keyval_name(event.keyval)
        if key in ('f', 'F'):
            self.toggle_fullscreen()
        elif key == 'Escape':
            if self.fullscreened:
                self.unfullscreen()
            else:
                self.close()
        elif key in ('q', 'Q'):
            self.close()
        elif key == 'space':
            self.command('cycle', 'pause')
            GLib.timeout_add(150, self._sync_pause_btn)
        elif key == 'Right':
            self.command('seek', 5)
        elif key == 'Left':
            self.command('seek', -5)
        elif key in ('n', 'N'):
            self.command('playlist-next', 'weak')
        elif key in ('p', 'P'):
            self.command('playlist-prev', 'weak')
        elif key == 'Up':
            self.command('add', 'volume', 5)
        elif key == 'Down':
            self.command('add', 'volume', -5)
        elif key in ('m', 'M'):
            self.command('cycle', 'mute')
        else:
            return False
        return True

    # ------------------------------------------------------------------ shutdown

    def shutdown(self, _widget):
        if self.closing:
            return
        self.closing = True
        if self._title_timer_id is not None:
            GLib.source_remove(self._title_timer_id)
            self._title_timer_id = None
        self._title_win.destroy()
        if self.process is not None and self.process.poll() is None:
            self.command('quit')
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
        self.runtime.cleanup()
        Gtk.main_quit()


if __name__ == '__main__':
    RoundedPlayer()
    Gtk.main()
