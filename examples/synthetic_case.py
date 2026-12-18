"""Create a one-slide example case at the supplied new directory."""
import json
import sys
from pathlib import Path
from pptx import Presentation


def create(root):
    root.mkdir(parents=True, exist_ok=False)
    turn = root / 'turns' / '001'
    decks = turn / 'deliverables'
    decks.mkdir(parents=True)
    (root / 'manifest.json').write_text(json.dumps({'case_id': 'example', 'schema_version': '1'}))
    (root / 'meta.json').write_text('{}')
    (turn / 'request.txt').write_text('Create a slide about planting a seed.')
    slides = Presentation()
    slide = slides.slides.add_slide(slides.slide_layouts[0])
    slide.shapes.title.text = 'Plant a seed'
    slide.placeholders[1].text = 'Add soil, water gently, and place in sunlight.'
    slides.save(decks / 'example.pptx')


if __name__ == '__main__':
    create(Path(sys.argv[1]))
