# Oncology Data (rama `oncologydata`)

Dataset hospitalario de Bolivia para Mob: scrapes Firecrawl → CSV de capacidad.

## Uso con MOBB (`main`)

```bash
# Desde el clon de main:
git fetch origin oncologydata
git checkout origin/oncologydata -- raw processed datasets etl docs validation references LICENSE requirements.txt
# o copiá esta carpeta a datasets/oncology/
python -m mob_mysql.etl_oncology --resumen
python -m mob_mysql.cargar_hospitales
python -m mob_mysql.cargar_medicos_demo
```

Repo principal: https://github.com/Wolnas/MOBB (rama `main`)
