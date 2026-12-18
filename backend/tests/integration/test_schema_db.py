import psycopg

from app.schema import SALES_TABLES, Column, get_schema_text, load_schema


def test_reads_exactly_the_sales_tables(readonly_conn: psycopg.Connection) -> None:
    tables = load_schema(readonly_conn)

    assert [table.name for table in tables] == list(SALES_TABLES)


def test_reads_table_description(readonly_conn: psycopg.Connection) -> None:
    tables = {table.name: table for table in load_schema(readonly_conn)}

    assert tables["customers"].description == "Clientes da loja virtual."


def test_reads_columns_with_exact_types_keys_and_descriptions(
    readonly_conn: psycopg.Connection,
) -> None:
    tables = {table.name: table for table in load_schema(readonly_conn)}

    assert tables["order_items"].columns == (
        Column("id", "integer", "Identificador do item.", primary_key=True),
        Column(
            "order_id",
            "integer",
            "Pedido ao qual o item pertence (referência a orders.id).",
            references="orders.id",
        ),
        Column(
            "product_id",
            "integer",
            "Produto vendido (referência a products.id).",
            references="products.id",
        ),
        Column("quantity", "integer", "Quantidade de unidades do produto no pedido."),
        Column(
            "unit_price",
            "numeric(10,2)",
            "Preço unitário praticado na venda, em reais (R$). "
            "O valor do item é quantity * unit_price.",
        ),
    )


def test_schema_text_is_ready_for_the_prompt(readonly_conn: psycopg.Connection) -> None:
    text = get_schema_text(readonly_conn)

    assert "customers: Clientes da loja virtual." in text
    assert "  state character(2): Sigla da UF do cliente (ex.: SP, RJ, MG)." in text
    assert "  customer_id integer FK -> customers.id: Cliente que fez o pedido" in text
