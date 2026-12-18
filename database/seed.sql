-- Dados fictícios de vendas, determinísticos. 
-- 200 clientes e 1.500 pedidos entre 2024-01-01 e 2025-12-31.

SELECT setseed(0.42);

INSERT INTO categories (name) VALUES
    ('Celulares'), ('Informática'), ('Eletrônicos'), ('Eletrodomésticos'), ('Móveis'),
    ('Livros'), ('Esporte e Lazer'), ('Brinquedos'), ('Beleza e Perfumaria'), ('Moda');

INSERT INTO products (name, category_id, price)
SELECT p.name, c.id, p.price
FROM (VALUES
    ('Smartphone Aurora X1', 'Celulares', 1899.00),
    ('Smartphone Aurora X1 Pro', 'Celulares', 3299.00),
    ('Smartphone Nimbus Lite', 'Celulares', 999.00),
    ('Fone Bluetooth Pulse', 'Celulares', 249.90),
    ('Carregador Turbo 30W', 'Celulares', 119.90),
    ('Capa Protetora Flex', 'Celulares', 59.90),
    ('Notebook Vertex 14', 'Informática', 4299.00),
    ('Notebook Vertex 16 Gamer', 'Informática', 7499.00),
    ('Monitor Clarity 27"', 'Informática', 1599.00),
    ('Teclado Mecânico Strike', 'Informática', 389.90),
    ('Mouse Sem Fio Glide', 'Informática', 129.90),
    ('SSD 1TB Rapid', 'Informática', 499.90),
    ('Smart TV Lumen 50"', 'Eletrônicos', 2799.00),
    ('Smart TV Lumen 65"', 'Eletrônicos', 4599.00),
    ('Soundbar Echo 2.1', 'Eletrônicos', 899.00),
    ('Caixa de Som Portátil Wave', 'Eletrônicos', 349.90),
    ('Console Orbit', 'Eletrônicos', 3999.00),
    ('Câmera de Segurança Wi-Fi', 'Eletrônicos', 229.90),
    ('Geladeira Frost Free 400L', 'Eletrodomésticos', 3899.00),
    ('Máquina de Lavar 12kg', 'Eletrodomésticos', 2499.00),
    ('Micro-ondas 30L', 'Eletrodomésticos', 699.00),
    ('Air Fryer 5L', 'Eletrodomésticos', 449.90),
    ('Aspirador Robô Sweep', 'Eletrodomésticos', 1299.00),
    ('Cafeteira Expresso Barista', 'Eletrodomésticos', 899.90),
    ('Sofá Retrátil 3 Lugares', 'Móveis', 2599.00),
    ('Mesa de Jantar 6 Lugares', 'Móveis', 1899.00),
    ('Cadeira de Escritório Ergo', 'Móveis', 999.00),
    ('Guarda-Roupa 6 Portas', 'Móveis', 1499.00),
    ('Estante para Livros', 'Móveis', 459.90),
    ('Rack para TV', 'Móveis', 549.90),
    ('Romance: O Vento do Sul', 'Livros', 49.90),
    ('Ficção Científica: Além de Órion', 'Livros', 59.90),
    ('Guia Prático de Python', 'Livros', 89.90),
    ('Receitas da Vovó', 'Livros', 69.90),
    ('História do Brasil Ilustrada', 'Livros', 119.90),
    ('Box Fantasia: As Crônicas de Arden', 'Livros', 199.90),
    ('Bicicleta Aro 29', 'Esporte e Lazer', 1799.00),
    ('Esteira Elétrica Run', 'Esporte e Lazer', 2999.00),
    ('Kit Halteres 20kg', 'Esporte e Lazer', 299.90),
    ('Tênis de Corrida Swift', 'Esporte e Lazer', 399.90),
    ('Barraca de Camping 4 Pessoas', 'Esporte e Lazer', 499.90),
    ('Bola de Futebol Oficial', 'Esporte e Lazer', 149.90),
    ('Blocos de Montar 500 Peças', 'Brinquedos', 229.90),
    ('Boneca Articulada Luna', 'Brinquedos', 129.90),
    ('Carrinho de Controle Remoto', 'Brinquedos', 249.90),
    ('Quebra-Cabeça 1000 Peças', 'Brinquedos', 89.90),
    ('Jogo de Tabuleiro Conquista', 'Brinquedos', 179.90),
    ('Pelúcia Urso Gigante', 'Brinquedos', 159.90),
    ('Perfume Floral 100ml', 'Beleza e Perfumaria', 349.90),
    ('Perfume Amadeirado 100ml', 'Beleza e Perfumaria', 389.90),
    ('Secador de Cabelo Pro', 'Beleza e Perfumaria', 259.90),
    ('Kit Skincare Diário', 'Beleza e Perfumaria', 179.90),
    ('Protetor Solar FPS 50', 'Beleza e Perfumaria', 69.90),
    ('Barbeador Elétrico', 'Beleza e Perfumaria', 299.90),
    ('Jaqueta Jeans', 'Moda', 249.90),
    ('Camiseta Básica Algodão', 'Moda', 59.90),
    ('Calça Chino', 'Moda', 179.90),
    ('Vestido Midi Estampado', 'Moda', 219.90),
    ('Mochila Urbana', 'Moda', 199.90),
    ('Relógio Analógico Classic', 'Moda', 399.90)
) AS p (name, category, price)
JOIN categories c ON c.name = p.category
ORDER BY c.id, p.price;

WITH
first_names (list) AS (
    SELECT ARRAY['Ana', 'Bruno', 'Carla', 'Daniel', 'Eduarda', 'Felipe', 'Gabriela', 'Henrique',
                 'Isabela', 'João', 'Larissa', 'Lucas', 'Mariana', 'Mateus', 'Natália', 'Otávio',
                 'Paula', 'Rafael', 'Sofia', 'Thiago', 'Vanessa', 'Vinícius', 'Beatriz', 'Gustavo']
),
last_names (list) AS (
    SELECT ARRAY['Silva', 'Santos', 'Oliveira', 'Souza', 'Rodrigues', 'Ferreira', 'Alves',
                 'Pereira', 'Lima', 'Gomes', 'Costa', 'Ribeiro', 'Martins', 'Carvalho',
                 'Almeida', 'Lopes', 'Barbosa', 'Rocha']
),
cities (list) AS (
    SELECT ARRAY[
        'São Paulo|SP', 'São Paulo|SP', 'São Paulo|SP', 'São Paulo|SP', 'Campinas|SP',
        'Santos|SP', 'Ribeirão Preto|SP', 'Rio de Janeiro|RJ', 'Rio de Janeiro|RJ',
        'Rio de Janeiro|RJ', 'Niterói|RJ', 'Belo Horizonte|MG', 'Belo Horizonte|MG',
        'Uberlândia|MG', 'Curitiba|PR', 'Curitiba|PR', 'Londrina|PR', 'Porto Alegre|RS',
        'Porto Alegre|RS', 'Florianópolis|SC', 'Joinville|SC', 'Salvador|BA', 'Salvador|BA',
        'Recife|PE', 'Fortaleza|CE', 'Goiânia|GO', 'Brasília|DF', 'Brasília|DF',
        'Manaus|AM', 'Belém|PA', 'Vitória|ES', 'Natal|RN']
),
picks AS MATERIALIZED (
    SELECT g, random() AS r_first, random() AS r_last, random() AS r_city, random() AS r_date
    FROM generate_series(1, 200) AS g
    ORDER BY g
)
INSERT INTO customers (name, city, state, created_at)
SELECT
    f.list[1 + floor(p.r_first * cardinality(f.list))::int] || ' '
        || l.list[1 + floor(p.r_last * cardinality(l.list))::int],
    split_part(c.list[1 + floor(p.r_city * cardinality(c.list))::int], '|', 1),
    split_part(c.list[1 + floor(p.r_city * cardinality(c.list))::int], '|', 2),
    date '2023-01-01' + floor(p.r_date * (date '2025-09-30' - date '2023-01-01' + 1))::int
FROM picks p, first_names f, last_names l, cities c
ORDER BY p.g;

WITH picks AS MATERIALIZED (
    SELECT g, 1 + floor(random() * 200)::int AS customer_id, random() AS r_date, random() AS r_status
    FROM generate_series(1, 1500) AS g
    ORDER BY g
),
dated AS (
    SELECT
        p.g,
        p.customer_id,
        p.r_status,
        s.start_date + floor(p.r_date * (date '2025-12-31' - s.start_date + 1))::int AS order_date
    FROM picks p
    JOIN customers c ON c.id = p.customer_id
    CROSS JOIN LATERAL (SELECT greatest(c.created_at, date '2024-01-01') AS start_date) s
)
INSERT INTO orders (customer_id, order_date, status)
SELECT
    customer_id,
    order_date,
    CASE
        WHEN r_status < 0.72 THEN 'entregue'
        WHEN r_status < 0.80 THEN 'enviado'
        WHEN r_status < 0.86 THEN 'pago'
        WHEN r_status < 0.90 THEN 'pendente'
        ELSE 'cancelado'
    END
FROM dated
ORDER BY order_date, g;

WITH order_picks AS MATERIALIZED (
    SELECT id AS order_id, 1 + floor(random() * 4)::int AS n_items, floor(random() * 60)::int AS base
    FROM orders
    ORDER BY id
),
item_picks AS MATERIALIZED (
    SELECT op.order_id, op.base, k AS position, random() AS r_qty, random() AS r_discount
    FROM order_picks op
    CROSS JOIN generate_series(1, op.n_items) AS k
    ORDER BY op.order_id, k
)
INSERT INTO order_items (order_id, product_id, quantity, unit_price)
SELECT
    ip.order_id,
    p.id,
    1 + floor(ip.r_qty * 3)::int,
    round(
        p.price * CASE
            WHEN ip.r_discount < 0.70 THEN 1.00
            WHEN ip.r_discount < 0.90 THEN 0.95
            ELSE 0.90
        END,
        2
    )
FROM item_picks ip
JOIN products p ON p.id = 1 + (ip.base + (ip.position - 1) * 17) % 60
ORDER BY ip.order_id, ip.position;
