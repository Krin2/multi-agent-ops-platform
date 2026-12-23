"""Genera data/knowledge/suppliers/catalogo-proveedores-2026.pdf (datos ficticios).

Solo se usa para regenerar el PDF de ejemplo de la base de conocimiento; requiere `fpdf2`
(dependencia de desarrollo). Los contactos usan el dominio reservado `.example`.

    python scripts/make_supplier_catalog.py
"""

from pathlib import Path

from fpdf import FPDF

OUTPUT = Path("data/knowledge/suppliers/catalogo-proveedores-2026.pdf")

PAGES = [
    (
        "Catalogo de proveedores 2026 - Indice y condiciones generales",
        [
            "Este catalogo reune los proveedores activos de la tienda y sus condiciones comerciales "
            "vigentes durante 2026.",
            "",
            "Condiciones generales",
            "- Forma de pago: 30 dias desde la recepcion de la mercaderia.",
            "- Las ordenes de reposicion se emiten una vez aprobadas por un administrador.",
            "- El plazo de entrega se cuenta desde la emision de la orden hasta la recepcion en deposito.",
            "- Los pedidos con danos de transporte se reclaman dentro de los 7 dias de la recepcion.",
            "",
            "Proveedores incluidos: Distribuidora Andina (cafeteras), Molinos del Sur (molinillos), "
            "Termoacero S.A. (termos) y Precision Global (balanzas).",
        ],
    ),
    (
        "Catalogo de proveedores 2026 - Fichas de proveedores",
        [
            "Distribuidora Andina - Cafetera Aroma X",
            "Plazo de entrega: 45 dias. Pedido minimo: 50 unidades. Contacto: ventas@andina.example",
            "",
            "Molinos del Sur - Molinillo Grano M",
            "Plazo de entrega: 30 dias. Pedido minimo: 100 unidades. Contacto: pedidos@molinos.example",
            "",
            "Termoacero S.A. - Termo Calor T",
            "Plazo de entrega: 20 dias. Pedido minimo: 60 unidades. Contacto: comercial@termoacero.example",
            "",
            "Precision Global - Balanza Precisa B (importacion)",
            "Plazo de entrega: 60 dias por transporte maritimo. Pedido minimo: 25 unidades. "
            "Contacto: export@precision.example",
            "",
            "Los productos importados requieren planificar la reposicion con mayor anticipacion.",
        ],
    ),
]


def build() -> None:
    pdf = FPDF()
    pdf.set_title("Catalogo de proveedores 2026")
    for title, lines in PAGES:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 15)
        pdf.multi_cell(0, 9, title, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
        pdf.set_font("Helvetica", "", 11)
        for line in lines:
            pdf.multi_cell(0, 7, line, new_x="LMARGIN", new_y="NEXT")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(OUTPUT))
    print(f"Generado {OUTPUT}")


if __name__ == "__main__":
    build()
