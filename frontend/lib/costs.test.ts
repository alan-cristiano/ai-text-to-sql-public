import { describe, expect, it } from "vitest";

import { costLabel, isLimitReached } from "./costs";

function plain(text: string): string {
  return text.replace(/\s/g, " ");
}

describe("costLabel", () => {
  it("mostra o gasto com 4 casas e o limite com 2, em dólar no formato brasileiro", () => {
    const label = costLabel({ totalCost: 0.0123, limit: 0.5 });

    expect(plain(label)).toBe("Gasto: US$ 0,0123 de US$ 0,50");
  });

  it("mostra uma sessão sem uso como zero", () => {
    const label = costLabel({ totalCost: 0, limit: 0.5 });

    expect(plain(label)).toBe("Gasto: US$ 0,0000 de US$ 0,50");
  });

  it("arredonda o gasto para 4 casas", () => {
    const label = costLabel({ totalCost: 0.00012345, limit: 0.5 });

    expect(plain(label)).toBe("Gasto: US$ 0,0001 de US$ 0,50");
  });

  it("avisa quando o limite da sessão foi atingido", () => {
    const label = costLabel({ totalCost: 0.5012, limit: 0.5 });

    expect(plain(label)).toBe(
      "Gasto: US$ 0,5012 de US$ 0,50 · limite da sessão atingido",
    );
  });
});

describe("isLimitReached", () => {
  it("é falso abaixo do limite", () => {
    expect(isLimitReached({ totalCost: 0.4999, limit: 0.5 })).toBe(false);
  });

  it("é verdadeiro no limite exato, como no backend (custo acumulado ≥ limite)", () => {
    expect(isLimitReached({ totalCost: 0.5, limit: 0.5 })).toBe(true);
  });

  it("é verdadeiro acima do limite", () => {
    expect(isLimitReached({ totalCost: 0.51, limit: 0.5 })).toBe(true);
  });
});
