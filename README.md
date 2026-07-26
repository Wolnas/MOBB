# Brain Tumor Classifier (rama `braintumor`)

ResNet18 afinada sobre resonancia magnética cerebral.
Clases: `glioma`, `meningioma`, `notumor`, `pituitary`.

## Contenido

- `src/` — train / predict / evaluate / model
- `models/best_model.pth` — pesos (~43 MB)
- `requirements.txt` — dependencias del entrenamiento original

## Uso con MOBB (`main`)

```bash
# En el clon de main:
mkdir -p modelo_tumores/pesos
git fetch origin braintumor
git checkout origin/braintumor -- models/best_model.pth
mv models/best_model.pth modelo_tumores/pesos/

pip install -r requirements-ia.txt --index-url https://download.pytorch.org/whl/cpu
```

La red da una **señal de prioridad** al médico; la lectura que vale es la suya.

Repo principal: https://github.com/Wolnas/MOBB (rama `main`)
