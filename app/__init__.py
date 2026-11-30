"""SnapMatch."""
import warnings

from PIL import Image

# docs/16 B9 "Corrupt or huge file": cap decode size so a huge or crafted image can't
# exhaust memory. Pillow only raises Image.DecompressionBombError past 2x this limit,
# and merely warns between 1x and 2x -- turn that warning into an error too, so
# anything over the cap is rejected the same way everywhere (caught as an Exception in
# storage.save_photo and matching.process_photo, both already report it as failed).
Image.MAX_IMAGE_PIXELS = 120_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)
