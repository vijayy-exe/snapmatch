"""SnapMatch."""
import pillow_heif

# Lets Pillow's Image.open() read HEIC/HEIF files straight from iPhones, everywhere
# in the app (storage.save_photo, faces.FaceEngine.detect) with no other changes.
pillow_heif.register_heif_opener()
