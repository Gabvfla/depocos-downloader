"""Single public Pinterest Pins, including the original image of a photo Pin."""
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from yt_dlp.extractor.pinterest import PinterestIE as VideoPinExtractor


class PinterestIE(VideoPinExtractor):
    def _extract_video(self, data, extract_formats=True):
        info = super()._extract_video(data, extract_formats)
        if (info.get('formats') or info.get('url') or data.get('is_video')
                or data.get('videos') or data.get('story_pin_data')):
            return info
        images = data.get('images') or {}
        image = images.get('orig') or max(info['thumbnails'], default={},
            key=lambda item: (item.get('width') or 0) * (item.get('height') or 0))
        url = image.get('url', '')
        ext = PurePosixPath(urlsplit(url).path).suffix.lower().lstrip('.')
        if ext not in {'jpg', 'jpeg', 'png', 'gif', 'webp', 'avif'}:
            raise ValueError('O Pinterest não disponibilizou uma imagem para este Pin.')
        info.pop('formats')
        info.update(url=url, ext=ext, acodec='none', pin_image=True,
                    title=info.get('title') or f"Pin {info['id']}")
        return info


def prepare_pin(ydl, url):
    host = urlsplit(url).hostname
    if host in ('pin.it', 'www.pin.it'):
        with ydl.urlopen(url) as response:
            url = response.url
        if not PinterestIE.suitable(url):
            raise ValueError('Compartilhe o link de um Pin individual do Pinterest.')
    if PinterestIE.suitable(url):
        ydl.add_info_extractor(PinterestIE())
    return url
