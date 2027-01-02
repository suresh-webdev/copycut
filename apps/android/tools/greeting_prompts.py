from pathlib import Path

from copycut_footage.content import Siglip

m = Siglip(Path.home() / ".cache/copycut/models/siglip2")
lines = [
    "a happy birthday greeting card with text and balloons",
    "happy new year wishes festival greetings text on an image",
    "a forwarded good morning message with flowers and a quote",
    "a digital invitation poster with large decorative text",
    "a screenshot of a phone chat or a text meme",
    "a festive greeting card illustration with lettering",
    "a candid photograph of a group of friends",
    "a travel photograph of mountains and nature",
    "a photo of a real birthday party with people and cake",
    "a street photograph of buildings and signs",
    "a photo of food on a table",
    "a scenic outdoor sunset landscape photograph",
    "a photo of fireworks over the city",
    "a selfie of a person",
]
m.text(lines).numpy().astype("<f4").tofile("apps/android/app/src/main/assets/greetings.f32")
