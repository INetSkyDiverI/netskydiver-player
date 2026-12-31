#!/usr/bin/env python3
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlparse

# Window shapes and mpv embedding need X11: on a Wayland desktop use XWayland.
os.environ['GDK_BACKEND'] = 'x11'
os.environ.pop('WAYLAND_DISPLAY', None)

import cairo
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkX11', '3.0')
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gdk, GdkX11, GLib, Gtk, Pango, PangoCairo
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

__version__ = '1.3.2'
RESAMPLING = getattr(Image, 'Resampling', Image)          # Pillow precedente alla 9.1 (Slackware 15)

BASE = Path(__file__).resolve().parent
# A yt-dlp placed next to the script wins over the system one.
YTDLP = BASE / 'yt-dlp' if (BASE / 'yt-dlp').exists() else shutil.which('yt-dlp') or 'yt-dlp'
# yt-dlp needs a JavaScript runtime: Deno (also next to the script) or Node.js 22+.
DENO = str(BASE / 'deno') if (BASE / 'deno').exists() else shutil.which('deno')
JS_RUNTIME = f'deno:{DENO}' if DENO else 'node'
ICON = '/usr/share/icons/hicolor/scalable/apps/mpv.svg'
# Se è installato ORION, dietro il vetro si vede il suo sfondo sfocato, come nei riquadri dell'HUD.
ORION_WALLPAPERS = Path.home() / 'ORION-Desktop-System' / 'assets' / 'graphics'

POSITION = (831, 240)          # dove si apre la finestra
_WIDTH, _HEIGHT = 850, 470
ICE, SKY, INK, AQUA = (185, 209, 229), (135, 198, 255), (246, 249, 250), (100, 236, 255)

# area video: rettangolo con gli angoli smussati dentro la cornice
VIDEO_X, VIDEO_Y, VIDEO_R, VIDEO_B = 14, 46, 836, 414
_C = 14
VIDEO = (
    (VIDEO_X + _C, VIDEO_Y), (VIDEO_R - _C, VIDEO_Y), (VIDEO_R, VIDEO_Y + _C), (VIDEO_R, VIDEO_B - _C),
    (VIDEO_R - _C, VIDEO_B), (VIDEO_X + _C, VIDEO_B), (VIDEO_X, VIDEO_B - _C), (VIDEO_X, VIDEO_Y + _C),
)
BUTTONS = {
    'close': (798, 13, 828, 41),
    'first': (287, 422, 339, 456),
    'prev': (345, 422, 397, 456),
    'pause': (403, 420, 447, 458),
    'next': (453, 422, 505, 456),
    'last': (511, 422, 563, 456),
    'mute': (706, 423, 748, 455),
    'full': (756, 423, 798, 455),
}


FORMAT = 'bestvideo[height<=720][vcodec!^=av01]+bestaudio/bestvideo[height<=720]+bestaudio/best'
CACHE = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'rounded-player' / 'brani.json'

# Script per mpv: se il brano è già stato preparato apre subito i flussi, senza richiamare yt-dlp.
LOADER = r"""
local utils = require 'mp.utils'
local cache = mp.get_opt('brani-cache')
local tries = {}
mp.add_hook('on_load', 9, function()
    local url = mp.get_property('stream-open-filename')
    -- dopo un rifiuto si salta la memoria e si chiede a yt-dlp un indirizzo nuovo
    local file = not tries[url] and io.open(cache, 'r')
    if not file then return end
    local data = utils.parse_json(file:read('*a'))
    file:close()
    local item = data and data[url]
    if not item or item.expire < os.time() + 600 then return end
    mp.set_property('stream-open-filename', item.video)
    if item.audio then mp.set_property_native('file-local-options/audio-files', {item.audio}) end
    mp.set_property('file-local-options/force-media-title', item.title)
    if item.agent then mp.set_property('file-local-options/user-agent', item.agent) end
end)
mp.register_event('end-file', function(event)          -- brano non partito: si riprova
    if event.reason ~= 'error' then return end
    for index, entry in ipairs(mp.get_property_native('playlist') or {}) do
        if entry.id == event.playlist_entry_id then
            local n = (tries[entry.filename] or 0) + 1
            tries[entry.filename] = n
            if n <= 3 then mp.commandv('playlist-play-index', index - 1) end
        end
    end
end)
mp.register_event('playback-restart', function() tries = {} end)
"""


class Prefetcher(threading.Thread):
    """Chiede a yt-dlp, in sottofondo, gli indirizzi dei brani che probabilmente verranno dopo."""

    def __init__(self):
        super().__init__(daemon=True)
        self.wanted = []
        self.wake = threading.Event()
        self.failed = set()
        try:
            self.items = json.loads(CACHE.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.items = {}

    def want(self, urls):
        if urls != self.wanted:
            self.wanted = urls
            self.wake.set()

    def fresh(self, url):
        return url in self.items and self.items[url]['expire'] > time.time() + 900

    @staticmethod
    def accepted(stream):
        """YouTube ogni tanto dà un indirizzo che poi rifiuta: lo si apre come farà mpv (con ffmpeg)."""
        if not shutil.which('ffprobe'):
            return True
        agent = stream.get('http_headers', {}).get('User-Agent')
        probe = ['ffprobe', '-v', 'error', *(['-user_agent', agent] if agent else []),
                 '-show_entries', 'format=format_name', stream['url']]
        return subprocess.run(probe, capture_output=True, timeout=30).returncode == 0

    def resolve(self, url):
        command = [str(YTDLP), '--js-runtimes', JS_RUNTIME, '--remote-components', 'ejs:github',
                   '--no-playlist', '-f', FORMAT, '-J', url]
        for _attempt in range(4):
            out = subprocess.run(command, capture_output=True, timeout=60, check=True).stdout
            info = json.loads(out)
            streams = info.get('requested_formats') or [info]
            if all(map(self.accepted, streams)):
                break
        else:
            raise ValueError('indirizzo sempre rifiutato')
        address = streams[0]['url']
        expire = parse_qs(urlparse(address).query).get('expire')
        return {
            'video': address,
            'audio': streams[1]['url'] if len(streams) > 1 else None,
            'agent': streams[0].get('http_headers', {}).get('User-Agent'),
            'title': info.get('title') or url,
            'expire': int(expire[0]) if expire else int(time.time()) + 3600,
        }

    def save(self):
        self.items = {u: i for u, i in self.items.items() if i['expire'] > time.time()}
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        partial = CACHE.with_suffix('.tmp')
        partial.write_text(json.dumps(self.items), encoding='utf-8')
        partial.replace(CACHE)

    def run(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            while True:
                url = next((u for u in self.wanted if not self.fresh(u) and u not in self.failed), None)
                if url is None:
                    break
                try:
                    self.items[url] = self.resolve(url)
                    self.save()
                except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                    self.failed.add(url)          # video non disponibile: ci penserà mpv


def orion_frame(width,height,rgb):
    """Vetro sfaccettato con riflessi con contorno luminoso: alone, doppia linea e angoli rifiniti."""
    S=3                                            # disegno ingrandito, poi ridotto: linee nitide
    accent=(*rgb,255)
    bright=tuple(round(c+(255-c)*.65) for c in rgb)

    def octagon(inset=0):
        pts=[(4,35),(35,4),(width-24,4),(width-4,24),(width-4,height-35),(width-35,height-4),(23,height-4),(4,height-23)]
        k=.414
        move=[(1,k),(k,1),(-k,1),(-1,k),(-1,-k),(-k,-1),(k,-1),(1,-k)]
        return [((x+mx*inset)*S,(y+my*inset)*S) for (x,y),(mx,my) in zip(pts,move)]

    size=(width*S,height*S)
    mask=Image.new('L',size); ImageDraw.Draw(mask).polygon(octagon(),fill=255)
    # lastra trasparente: tinta leggera, lo sfondo sfocato dietro fa il vetro
    gradient=Image.new('RGBA',size); gd=ImageDraw.Draw(gradient)
    for x in range(width):
        ratio=x/(width-1)
        tint=0.10+0.08*ratio
        color=tuple(round(6*(1-tint)+channel*tint) for channel in rgb)
        gd.rectangle((x*S,0,x*S+S-1,size[1]),fill=(*color,round(142-30*ratio)))
    gradient.putalpha(ImageChops.multiply(gradient.getchannel('A'),mask))
    panel=Image.new('RGBA',size)
    panel.alpha_composite(gradient)
    # riflessi morbidi, senza linee: luce dall'alto, chiarore nell'angolo e bordo che rifrange
    shine=Image.new('L',size,0); sd=ImageDraw.Draw(shine)
    top=max(1,round(height*.55))
    for y in range(top):
        sd.rectangle((0,y*S,size[0],y*S+S-1),fill=round(40*(1-y/top)**2))
    for y in range(height-30,height):
        sd.rectangle((0,y*S,size[0],y*S+S-1),fill=round(18*((y-height+30)/30)**2))
    spot=Image.new('L',size,0)
    ImageDraw.Draw(spot).ellipse((-width*.20*S,-height*.55*S,width*.55*S,height*.42*S),fill=30)
    shine=ImageChops.add(shine,spot.filter(ImageFilter.GaussianBlur(min(width,height)*.14*S)))
    rim=Image.new('L',size,0); rd=ImageDraw.Draw(rim)
    edge=octagon(3)
    rd.line([*edge,edge[0],edge[1]],fill=62,width=7*S,joint='curve')
    shine=ImageChops.add(shine,rim.filter(ImageFilter.GaussianBlur(5*S)))
    # grana finissima del vetro smerigliato
    grain=Image.effect_noise((width,height),22).resize(size,RESAMPLING.NEAREST).point(lambda v:max(0,v-128)//6)
    shine=ImageChops.add(shine,grain)
    white=Image.new('RGBA',size,(235,248,255,0)); white.putalpha(ImageChops.multiply(shine,mask))
    panel.alpha_composite(white)
    glow=Image.new('RGBA',size); gl=ImageDraw.Draw(glow)
    gl.ellipse(((width-263)*S,43*S,(width-32)*S,(height-22)*S),fill=(*rgb,40))
    glow=glow.filter(ImageFilter.GaussianBlur(38*S));glow.putalpha(ImageChops.multiply(glow.getchannel('A'),mask));panel.alpha_composite(glow)

    def trace(draw,points,fill,w):
        draw.line([*points,points[1]],fill=fill,width=round(w*S),joint='curve')

    ring=octagon()+[octagon()[0]]
    corners=[[(5,80),(5,35),(35,5),(225,5)],
             [(width-205,height-5),(width-35,height-5),(width-5,height-35),(width-5,height-81)]]
    corners=[[(x*S,y*S) for x,y in path] for path in corners]
    # alone: una luce morbida attorno a tutto il bordo, più forte sugli angoli
    light=Image.new('RGBA',size,(*rgb,0)); ld=ImageDraw.Draw(light)
    trace(ld,ring,(*rgb,115),3)
    for path in corners: ld.line(path,fill=(*rgb,215),width=5*S,joint='curve')
    panel.alpha_composite(light.filter(ImageFilter.GaussianBlur(2.5*S)))
    d=ImageDraw.Draw(panel)
    d.line(octagon(2.4)[:4],fill=(255,255,255,65),width=round(.6*S),joint='curve')      # spigolo del vetro illuminato
    trace(d,ring,(*rgb,205),.8)                                   # linea esterna
    trace(d,octagon(6)+[octagon(6)[0]],(*rgb,65),.5)               # filo interno
    for path in corners:                                           # angoli con anima chiara
        d.line(path,fill=accent,width=2*S,joint='curve')
        d.line(path,fill=(*bright,255),width=round(.7*S),joint='curve')
        for x,y in (path[0],path[-1]):
            d.ellipse((x-2.1*S,y-2.1*S,x+2.1*S,y+2.1*S),fill=(*bright,255))
    # tacche sugli altri due angoli
    for path in ([(width-62,9),(width-26,9),(width-9,26),(width-9,62)],[(9,height-60),(9,height-25),(25,height-9),(60,height-9)]):
        d.line([(x*S,y*S) for x,y in path],fill=(*bright,165),width=S,joint='curve')
    d.line([(25*S,(height-13)*S),(min(465,width-36)*S,(height-13)*S)],fill=(*rgb,100),width=S)
    d.line([(34*S,16*S),(228*S,16*S)],fill=(*rgb,75),width=S)
    return panel.resize((width,height),RESAMPLING.LANCZOS)


def to_cairo(image):
    """Immagine PIL -> superficie cairo (con i dati da tenere in vita)."""
    data = bytearray(image.convert('RGBA').convert('RGBa').tobytes('raw', 'BGRa'))
    w, h = image.size
    return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, w, h, w * 4), data


def wallpaper_file(width, height):
    found = [p for slot in ('first', 'second') for p in ORION_WALLPAPERS.glob(f'{slot}-{width}x{height}.jpg')]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def blurred(path):
    with Image.open(path) as source:
        size = source.size
        small = source.convert('RGB').resize((size[0] // 4, size[1] // 4), RESAMPLING.BILINEAR)
    soft = small.filter(ImageFilter.GaussianBlur(4))
    soft = ImageEnhance.Color(ImageEnhance.Brightness(soft).enhance(1.12)).enhance(1.25)
    return to_cairo(soft.resize(size, RESAMPLING.BICUBIC))


class RoundedPlayer(Gtk.Window):
    def __init__(self, mpv_options=()):
        super().__init__(title='Playlist YouTube')
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_workarea()
        self.base_width = min(_WIDTH, area.width)
        self.base_height = _HEIGHT
        self.set_default_size(self.base_width, self.base_height)
        self.set_decorated(False)
        self.fullscreened = False
        self.move(*POSITION)

        self.paused = False
        self.muted = False
        self.track = ''
        self.loading = False
        self.prefetch = Prefetcher()
        self.hover = self.held_button = None
        self.panel = to_cairo(orion_frame(_WIDTH, _HEIGHT, ICE))
        self.backdrop = None
        self.backdrop_key = None
        self.load_backdrop()

        css = Gtk.CssProvider()
        css.load_from_data(b'.technology-window, .video { background-color: #000; }')
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.get_style_context().add_class('technology-window')

        overlay = Gtk.Overlay()
        self.frame = Gtk.DrawingArea()
        self.frame.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                              | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.frame.connect('draw', self.draw_frame)
        self.frame.connect('button-press-event', self.frame_pressed)
        self.frame.connect('button-release-event', self.frame_released)
        self.frame.connect('motion-notify-event', self.frame_motion)
        self.frame.connect('leave-notify-event', self.frame_left)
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
        self.connect('configure-event', self.moved)

        self.layout_video()
        self.show_all()
        self.update_shapes()
        self.video.grab_focus()
        GLib.idle_add(self.start_player)

    # ------------------------------------------------------------------ frame geometry

    def polygon_region(self, points, origin_x, origin_y, width, height):
        surface = cairo.ImageSurface(cairo.FORMAT_A1, width, height)
        cr = cairo.Context(surface)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        for x, y in points:
            cr.line_to(x - origin_x, y - origin_y)
        cr.close_path()
        cr.fill()
        surface.flush()
        return Gdk.cairo_region_create_from_surface(surface)

    def outline(self):
        w, h = self.base_width, self.base_height
        return ((1, 34), (34, 1), (w - 23, 1), (w - 1, 23), (w - 1, h - 34), (w - 34, h - 1), (22, h - 1), (1, h - 22))

    def layout_video(self):
        margins = (0, 0, 0, 0)
        if not self.fullscreened:
            margins = (VIDEO_X, VIDEO_Y, self.base_width - VIDEO_R, self.base_height - VIDEO_B)
        self.video.set_margin_start(margins[0])
        self.video.set_margin_top(margins[1])
        self.video.set_margin_end(margins[2])
        self.video.set_margin_bottom(margins[3])

    def update_shapes(self):
        window = self.get_window()
        if window is None:
            return
        region = None
        if not self.fullscreened:
            region = self.polygon_region(self.outline(), 0, 0, self.base_width, self.base_height)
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

    # ------------------------------------------------------------------ disegno

    def load_backdrop(self):
        screen = Gdk.Screen.get_default()
        path = wallpaper_file(screen.get_width(), screen.get_height())
        key = (path, path.stat().st_mtime) if path else None
        if key != self.backdrop_key:
            self.backdrop_key = key
            try:
                self.backdrop = blurred(path) if path else None
            except OSError:
                self.backdrop = None
            return True
        return False

    def moved(self, *_args):
        self.frame.queue_draw()            # il vetro segue lo sfondo sotto la finestra
        return False

    def write(self, cr, x, y, value, size, color, width, mono=False, center=False):
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription('JetBrains Mono Bold' if mono else 'Noto Sans Display Semi-Condensed Bold')
        font.set_absolute_size(size * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(value, -1)
        layout.set_width(int(width * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        if center:
            x -= layout.get_pixel_size()[0] / 2
        cr.set_source_rgb(*(c / 255 for c in color))
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, layout)

    def draw_frame(self, _widget, cr):
        if self.fullscreened:
            cr.set_source_rgb(0, 0, 0)
            cr.paint()
            return False
        cr.set_source_rgb(0.03, 0.05, 0.08)
        cr.paint()
        if self.backdrop:
            x, y = self.get_position()
            cr.set_source_surface(self.backdrop[0], -x, -y)
            cr.paint()
        cr.set_source_surface(self.panel[0], 0, 0)
        cr.paint()
        # bordo sottile attorno al video, con gli angoli in evidenza
        for width, alpha in ((5, .14), (1.2, .85)):
            cr.new_path()
            for px, py in VIDEO:
                cr.line_to(px, py)
            cr.close_path()
            cr.set_source_rgba(*(c / 255 for c in ICE), alpha)
            cr.set_line_width(width)
            cr.stroke()
        self.write(cr, 40, 19, 'PLAYER', 18, SKY, 90, mono=True)
        self.write(cr, 128, 19, self.get_title() or '', 18, INK, 650)
        position = self.command('get_property', 'playlist-pos')
        count = self.command('get_property', 'playlist-count')
        if isinstance(position, int) and position >= 0 and count:
            self.write(cr, 40, 431, f'BRANO {position + 1} / {count}', 14, ICE, 200, mono=True)
        if self.loading:
            self.write(cr, 200, 431, 'CARICO…', 14, AQUA, 130, mono=True)
        for name in BUTTONS:
            self.draw_button(cr, name)
        return False

    def draw_button(self, cr, name):
        left, top, right, bottom = BUTTONS[name]
        w, h = right - left, bottom - top
        cx, cy = left + w / 2, top + h / 2
        hover, held = self.hover == name, self.held_button == name
        tint = (255, 110, 120) if name == 'close' else AQUA if name == 'pause' else ICE

        def shape():
            cut = 9
            cr.new_path()
            for point in ((left + cut, top), (right - cut, top), (right, top + cut), (right, bottom - cut),
                          (right - cut, bottom), (left + cut, bottom), (left, bottom - cut), (left, top + cut)):
                cr.line_to(*point)
            cr.close_path()

        color = [c / 255 for c in tint]
        if hover or held:                       # alone al passaggio del puntatore
            shape()
            cr.set_source_rgba(*color, .28)
            cr.set_line_width(7)
            cr.stroke()
        shape()
        gloss = cairo.LinearGradient(0, top, 0, bottom)
        gloss.add_color_stop_rgba(0, 1, 1, 1, .08 if held else .22)
        gloss.add_color_stop_rgba(.5, 1, 1, 1, .05)
        gloss.add_color_stop_rgba(1, *color, .30 if held else .12)
        cr.set_source_rgba(.02, .05, .09, .55)
        cr.fill_preserve()
        cr.set_source(gloss)
        cr.fill_preserve()
        cr.set_source_rgba(*color, 1 if hover or held else .7)
        cr.set_line_width(1.2)
        cr.stroke()

        cr.save()
        cr.translate(cx, cy + (1 if held else 0))
        cr.set_source_rgb(*(c / 255 for c in (INK if not hover else tint)))
        cr.set_line_width(2.2)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)

        def triangle(x, direction, size=7):
            cr.move_to(x - size * .7 * direction, -size)
            cr.line_to(x + size * .8 * direction, 0)
            cr.line_to(x - size * .7 * direction, size)
            cr.close_path()
            cr.fill()

        if name == 'close':
            for dx in (-1, 1):
                cr.move_to(-6 * dx, -6)
                cr.line_to(6 * dx, 6)
            cr.stroke()
        elif name in ('prev', 'next'):
            d = 1 if name == 'next' else -1
            triangle(-3 * d, d)
            cr.rectangle(7 * d - 1.5, -7, 3, 14)
            cr.fill()
        elif name in ('first', 'last'):            # doppia freccia contro la barra
            d = 1 if name == 'last' else -1
            triangle(-8 * d, d, 6)
            triangle(1 * d, d, 6)
            cr.rectangle(10 * d - 1.5, -7, 3, 14)
            cr.fill()
        elif name == 'pause':
            if self.paused:
                triangle(1, 1, 9)
            else:
                cr.rectangle(-7, -9, 5, 18)
                cr.rectangle(2, -9, 5, 18)
                cr.fill()
        elif name == 'mute':
            for point in ((-9, -3), (-5, -3), (0, -8), (0, 8), (-5, 3), (-9, 3)):
                cr.line_to(*point)
            cr.close_path()
            cr.fill()
            if self.muted:
                for dx in (-1, 1):
                    cr.move_to(7 - 4 * dx, -4)
                    cr.line_to(7 + 4 * dx, 4)
                cr.stroke()
            else:
                for r in (5, 9):
                    cr.new_path()
                    cr.arc(1, 0, r, -.8, .8)
                    cr.stroke()
        else:                                    # schermo intero: quattro angoli
            for dx in (-1, 1):
                for dy in (-1, 1):
                    cr.move_to(9 * dx, 3 * dy)
                    cr.line_to(9 * dx, 8 * dy)
                    cr.line_to(4 * dx, 8 * dy)
            cr.stroke()
        cr.restore()

    # ------------------------------------------------------------------ mouse

    def button_at(self, x, y):
        if self.fullscreened:
            return None
        for name, (left, top, right, bottom) in BUTTONS.items():
            if left <= x < right and top <= y < bottom:
                return name
        return None

    def frame_pressed(self, _widget, event):
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS or self.fullscreened:
            return False
        name = self.button_at(event.x, event.y)
        if name:
            self.held_button = name
            self.frame.queue_draw()
        else:
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        return True

    def frame_released(self, _widget, event):
        if event.button != 1 or not self.held_button:
            return False
        name, self.held_button = self.held_button, None
        self.frame.queue_draw()
        if self.button_at(event.x, event.y) != name:        # rilasciato fuori: annullato
            return True
        if name == 'close':
            self.close()
            return True
        if name in ('first', 'last'):
            self.jump(name == 'last')
        elif name == 'prev':
            self.skip('playlist-prev')
        elif name == 'next':
            self.skip('playlist-next')
        elif name == 'pause':
            self.command('cycle', 'pause')
        elif name == 'mute':
            self.command('cycle', 'mute')
        else:
            self.toggle_fullscreen()
        GLib.timeout_add(150, self._sync_state)
        return True

    def frame_motion(self, widget, event):
        name = self.button_at(event.x, event.y)
        if name != self.hover:
            self.hover = name
            widget.queue_draw()
        widget.get_window().set_cursor(Gdk.Cursor.new_from_name(widget.get_display(), 'pointer' if name else 'move'))
        return False

    def frame_left(self, widget, _event):
        self.hover = None
        widget.queue_draw()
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

    # ------------------------------------------------------------------ shared helpers

    def _sync_state(self):
        paused = bool(self.command('get_property', 'pause'))
        muted = bool(self.command('get_property', 'mute'))
        if (paused, muted) != (self.paused, self.muted):
            self.paused, self.muted = paused, muted
            self.frame.queue_draw()
        return False

    # ------------------------------------------------------------------ player

    def skip(self, direction):
        """Cambia brano e mostra subito il nuovo titolo, senza aspettare il controllo periodico."""
        self.command(direction, 'weak')
        GLib.timeout_add(60, self._show_track)

    def jump(self, last):
        """Primo o ultimo brano della playlist."""
        count = self.command('get_property', 'playlist-count')
        if count:
            self.command('playlist-play-index', count - 1 if last else 0)
            GLib.timeout_add(60, self._show_track)

    def _show_track(self):
        position = self.command('get_property', 'playlist-pos')
        if not isinstance(position, int) or position < 0:
            return False
        self.loading = self.command('get_property', 'duration') is None
        name = self.command('get_property', f'playlist/{position}/title')
        title = name if self.loading else self.command('get_property', 'media-title')
        if title and title != self.get_title():
            self.set_title(title)
        self.track = position
        self.frame.queue_draw()
        return False

    def neighbours(self, position):
        """Prossimo, precedente, quello dopo, brano in corso (per la riapertura), primo e ultimo."""
        count = self.command('get_property', 'playlist-count')
        if not isinstance(position, int) or position < 0 or not count:
            return []
        indexes = [(position + 1) % count, (position - 1) % count, (position + 2) % count, position, 0, count - 1]
        urls = [self.command('get_property', f'playlist/{i}/filename') for i in dict.fromkeys(indexes)]
        return [u for u in urls if u and u.startswith('http')]

    def start_player(self):
        xid = self.video.get_window().get_xid()
        loader = Path(self.runtime.name) / 'brani.lua'
        loader.write_text(LOADER, encoding='utf-8')
        self.prefetch.start()
        args = [
            'mpv', '--force-window=yes', '--osc=no', '--osd-level=0',
            '--panscan=1', '--keepaspect=yes', '--video-unscaled=no',
            '--input-vo-keyboard=no', '--input-cursor=no', '--cursor-autohide=1000', f'--wid={xid}',
            f'--input-ipc-server={self.socket_path}', '--keep-open=yes', '--loop-playlist=inf',
            f'--script={loader}',
            f'--script-opts=ytdl_hook-ytdl_path={YTDLP},ytdl_hook-try_ytdl_first=yes,ytdl_hook-exclude=googlevideo%.com,brani-cache={CACHE}',
            f'--ytdl-format={FORMAT}',
            f'--ytdl-raw-options=js-runtimes={JS_RUNTIME},remote-components=ejs:github',
            '--hwdec=auto-safe',
            '--video-sync=audio',
            # pulse (anche PipeWire): con alsa, se imposto in mpv.conf, il brano successivo resta fermo;
            # la virgola finale lascia a mpv le altre uscite se pulse manca
            '--ao=pulse,',
            '--audio-device=auto',                  # non blocca la scheda agli altri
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
        position = self.command('get_property', 'playlist-pos')
        changed = self.load_backdrop()
        loading = self.command('get_property', 'duration') is None
        if loading:
            title = self.command('get_property', f'playlist/{position}/title') or title
        else:
            # si preparano i vicini solo quando il brano in corso è partito
            self.prefetch.want(self.neighbours(position))
        if loading != self.loading:
            self.loading = loading
            changed = True
        if title and title != self.get_title():
            self.set_title(title)
            changed = True
        if changed or position != self.track:
            self.track = position
            self.frame.queue_draw()
        self._sync_state()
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
            GLib.timeout_add(150, self._sync_state)
        elif key == 'Right':
            self.command('seek', 5)
        elif key == 'Left':
            self.command('seek', -5)
        elif key in ('Home', 'End'):
            self.jump(key == 'End')
        elif key in ('n', 'N'):
            self.skip('playlist-next')
        elif key in ('p', 'P'):
            self.skip('playlist-prev')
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
