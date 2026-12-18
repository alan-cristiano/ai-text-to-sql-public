from app.schema import SALES_TABLES, Column, Table, format_schema


def test_sales_tables_lists_the_five_sales_tables() -> None:
    assert set(SALES_TABLES) == {"customers", "categories", "products", "orders", "order_items"}


def test_table_line_shows_name_and_description() -> None:
    table = Table(name="categories", description="Categorias de produto.", columns=())

    assert format_schema([table]) == "categories: Categorias de produto."


def test_column_line_shows_name_type_and_description() -> None:
    table = Table(
        name="categories",
        description="Categorias de produto.",
        columns=(Column(name="name", type="text", description="Nome da categoria."),),
    )

    assert format_schema([table]).splitlines()[1] == "  name text: Nome da categoria."


def test_primary_key_column_is_marked_pk() -> None:
    table = Table(
        name="categories",
        description="Categorias de produto.",
        columns=(
            Column(name="id", type="integer", description="Identificador.", primary_key=True),
        ),
    )

    assert format_schema([table]).splitlines()[1] == "  id integer PK: Identificador."


def test_foreign_key_column_shows_referenced_table_and_column() -> None:
    table = Table(
        name="orders",
        description="Pedidos.",
        columns=(
            Column(
                name="customer_id",
                type="integer",
                description="Cliente que fez o pedido.",
                references="customers.id",
            ),
        ),
    )

    assert (
        format_schema([table]).splitlines()[1]
        == "  customer_id integer FK -> customers.id: Cliente que fez o pedido."
    )


def test_missing_descriptions_are_omitted() -> None:
    table = Table(
        name="orders",
        description=None,
        columns=(Column(name="status", type="text", description=None),),
    )

    assert format_schema([table]) == "orders\n  status text"


def test_tables_are_separated_by_blank_line_in_given_order() -> None:
    tables = [
        Table(name="customers", description="Clientes.", columns=()),
        Table(name="orders", description="Pedidos.", columns=()),
    ]

    assert format_schema(tables) == "customers: Clientes.\n\norders: Pedidos."
