CREATE TABLE customers (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text    NOT NULL,
    city       text    NOT NULL,
    state      char(2) NOT NULL,
    created_at date    NOT NULL
);

CREATE TABLE categories (
    id   integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE
);

CREATE TABLE products (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text          NOT NULL,
    category_id integer       NOT NULL REFERENCES categories (id),
    price       numeric(10, 2) NOT NULL CHECK (price >= 0)
);

CREATE TABLE orders (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers (id),
    order_date  date    NOT NULL,
    status      text    NOT NULL
        CHECK (status IN ('pendente', 'pago', 'enviado', 'entregue', 'cancelado'))
);

CREATE TABLE order_items (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id   integer        NOT NULL REFERENCES orders (id),
    product_id integer        NOT NULL REFERENCES products (id),
    quantity   integer        NOT NULL CHECK (quantity > 0),
    unit_price numeric(10, 2) NOT NULL CHECK (unit_price >= 0)
);

CREATE INDEX ON products (category_id);
CREATE INDEX ON orders (customer_id);
CREATE INDEX ON orders (order_date);
CREATE INDEX ON order_items (order_id);
CREATE INDEX ON order_items (product_id);

COMMENT ON TABLE customers IS 'Clientes da loja virtual.';
COMMENT ON COLUMN customers.id IS 'Identificador do cliente.';
COMMENT ON COLUMN customers.name IS 'Nome completo do cliente.';
COMMENT ON COLUMN customers.city IS 'Cidade do cliente.';
COMMENT ON COLUMN customers.state IS 'Sigla da UF do cliente (ex.: SP, RJ, MG).';
COMMENT ON COLUMN customers.created_at IS 'Data de cadastro do cliente na loja.';

COMMENT ON TABLE categories IS 'Categorias de produto.';
COMMENT ON COLUMN categories.id IS 'Identificador da categoria.';
COMMENT ON COLUMN categories.name IS 'Nome da categoria (ex.: Informática, Livros).';

COMMENT ON TABLE products IS 'Produtos vendidos na loja.';
COMMENT ON COLUMN products.id IS 'Identificador do produto.';
COMMENT ON COLUMN products.name IS 'Nome do produto.';
COMMENT ON COLUMN products.category_id IS 'Categoria do produto (referência a categories.id).';
COMMENT ON COLUMN products.price IS 'Preço de tabela atual do produto, em reais (R$).';

COMMENT ON TABLE orders IS 'Pedidos feitos pelos clientes. Um pedido tem um ou mais itens em order_items.';
COMMENT ON COLUMN orders.id IS 'Identificador do pedido.';
COMMENT ON COLUMN orders.customer_id IS 'Cliente que fez o pedido (referência a customers.id).';
COMMENT ON COLUMN orders.order_date IS 'Data em que o pedido foi feito.';
COMMENT ON COLUMN orders.status IS
    'Situação do pedido: pendente (aguardando pagamento), pago, enviado, entregue ou cancelado. '
    'Pedidos cancelados não contam como venda nem faturamento.';

COMMENT ON TABLE order_items IS 'Itens de cada pedido (produto, quantidade e preço praticado).';
COMMENT ON COLUMN order_items.id IS 'Identificador do item.';
COMMENT ON COLUMN order_items.order_id IS 'Pedido ao qual o item pertence (referência a orders.id).';
COMMENT ON COLUMN order_items.product_id IS 'Produto vendido (referência a products.id).';
COMMENT ON COLUMN order_items.quantity IS 'Quantidade de unidades do produto no pedido.';
COMMENT ON COLUMN order_items.unit_price IS
    'Preço unitário praticado na venda, em reais (R$). O valor do item é quantity * unit_price.';

GRANT USAGE ON SCHEMA public TO readonly_user;
GRANT SELECT ON customers, categories, products, orders, order_items TO readonly_user;

CREATE TABLE usage_logs (
    id            bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id    uuid          NOT NULL,
    model         text          NOT NULL,
    input_tokens  integer       NOT NULL CHECK (input_tokens >= 0),
    output_tokens integer       NOT NULL CHECK (output_tokens >= 0),
    cost          numeric(12,8) NOT NULL CHECK (cost >= 0),
    created_at    timestamptz   NOT NULL DEFAULT now()
);

CREATE INDEX usage_logs_session_id_idx ON usage_logs (session_id);
