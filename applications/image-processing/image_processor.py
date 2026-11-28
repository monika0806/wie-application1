import math
from io import BytesIO

from PIL import Image, ImageFilter

from metrics import instrument_image_processing


SUPPORTED_OPERATIONS = {"grayscale", "resize", "blur"}
MAX_IMAGE_WIDTH = 10_000
MAX_IMAGE_HEIGHT = 10_000
MAX_IMAGE_PIXELS = 40_000_000
MAX_BLUR_RADIUS = 100


class ImageValidationError(ValueError):
    pass


def validate_dimensions(width, height):
    if (
        width <= 0
        or height <= 0
        or width > MAX_IMAGE_WIDTH
        or height > MAX_IMAGE_HEIGHT
        or width * height > MAX_IMAGE_PIXELS
    ):
        raise ImageValidationError("Image dimensions exceed the allowed limits.")


def validate_operation(operation, parameters):
    if operation not in SUPPORTED_OPERATIONS:
        raise ImageValidationError("Operation must be grayscale, resize, or blur.")

    if operation == "resize":
        width = parameters.get("width")
        height = parameters.get("height")
        if (
            isinstance(width, bool)
            or not isinstance(width, int)
            or isinstance(height, bool)
            or not isinstance(height, int)
        ):
            raise ImageValidationError(
                "Resize operation requires integer width and height."
            )
        validate_dimensions(width, height)
    elif operation == "blur":
        radius = parameters.get("blur_radius", 2)
        if (
            isinstance(radius, bool)
            or not isinstance(radius, (int, float))
            or radius < 0
            or radius > MAX_BLUR_RADIUS
            or not math.isfinite(radius)
        ):
            raise ImageValidationError(
                f"blur_radius must be a number from 0 to {MAX_BLUR_RADIUS}."
            )


def inspect_image(image_bytes):
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image_format = image.format
            width, height = image.size
            validate_dimensions(width, height)
            image.verify()
    except ImageValidationError:
        raise
    except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageValidationError("The uploaded file is not a valid supported image.") from exc

    if image_format not in {"PNG", "JPEG"}:
        raise ImageValidationError("Only PNG and JPEG images are supported.")
    return width, height, image_format


@instrument_image_processing
def process_image(input_path, output_path, operation, parameters=None):
    parameters = parameters or {}
    validate_operation(operation, parameters)

    with Image.open(input_path) as source:
        validate_dimensions(*source.size)
        source.load()

        if operation == "grayscale":
            result = source.convert("L")
        elif operation == "resize":
            result = source.resize(
                (parameters["width"], parameters["height"]),
                Image.Resampling.LANCZOS,
            )
        else:
            result = source.filter(
                ImageFilter.GaussianBlur(parameters.get("blur_radius", 2))
            )

        result_size = result.size
        try:
            result.save(output_path, format="PNG")
        finally:
            result.close()

        return result_size
