import argparse
import torch
import torch.nn.functional as F
from torchvision import transforms
from PIL import Image
from src.model import create_model

CLASS_NAMES = ["glioma", "meningioma", "notumor", "pituitary"]

transform = transforms.Compose(
    [
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(
            mean=[0.485, 0.456, 0.406],
            std=[0.229, 0.224, 0.225],
        ),
    ]
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image_path", type=str)
    args = parser.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = create_model()
    model.load_state_dict(
        torch.load("models/best_model.pth", map_location=device)
    )
    model.to(device)
    model.eval()

    image = Image.open(args.image_path).convert("RGB")
    tensor = transform(image).unsqueeze(0).to(device)

    with torch.no_grad():
        output = model(tensor)
        probabilities = F.softmax(output, dim=1)

    pred_idx = torch.argmax(probabilities, dim=1).item()
    confidence = probabilities[0, pred_idx].item() * 100

    print(f"Predicted class: {CLASS_NAMES[pred_idx]}")
    print(f"Confidence: {confidence:.2f}%")

    for i, name in enumerate(CLASS_NAMES):
        prob = probabilities[0, i].item() * 100
        print(f"{name}: {prob:.2f}%")


if __name__ == "__main__":
    main()
