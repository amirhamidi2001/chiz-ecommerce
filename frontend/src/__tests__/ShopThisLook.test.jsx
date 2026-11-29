// "Shop this look" widget on the blog post page (Task 19.1.2.x; data from the
// backend's PostDetailSerializer.product_tags, Task 19.1.1.1).
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, it, expect } from "vitest";

import ShopThisLook from "../components/ShopThisLook";
import { formatToman } from "../utils/money";

const HEADING = "در این پست ببینید";
const UNAVAILABLE = "ناموجود";
const FALLBACK = "/assets/img/product/product-1.webp";

// The API sends product_price in RIAL; the customer must read TOMAN.
const makeTag = (overrides = {}) => ({
  product_id: 1,
  product_name: "Gentle Cleanser",
  product_slug: "gentle-cleanser",
  product_thumbnail: "http://api.test/media/products/thumbnails/cleanser.jpg",
  product_price: 299900, // 29,990 Toman
  note: "Step 1: Cleanser",
  order: 1,
  ...overrides,
});

const renderWidget = (tags) =>
  render(
    <MemoryRouter>
      <ShopThisLook tags={tags} />
    </MemoryRouter>
  );

describe("ShopThisLook", () => {
  describe("with tagged products", () => {
    it("renders the heading and one card per tagged product", () => {
      renderWidget([
        makeTag(),
        makeTag({ product_id: 2, product_name: "Vitamin C Serum", product_slug: "vitamin-c-serum" }),
        makeTag({ product_id: 3, product_name: "Daily SPF", product_slug: "daily-spf" }),
      ]);

      expect(screen.getByRole("heading", { name: HEADING })).toBeInTheDocument();
      expect(screen.getAllByRole("listitem")).toHaveLength(3);
      expect(screen.getByText("Gentle Cleanser")).toBeInTheDocument();
      expect(screen.getByText("Vitamin C Serum")).toBeInTheDocument();
      expect(screen.getByText("Daily SPF")).toBeInTheDocument();
    });

    it("keeps the order the API sent (does not re-sort)", () => {
      renderWidget([
        makeTag({ product_id: 5, product_name: "First", order: 1 }),
        makeTag({ product_id: 2, product_name: "Second", order: 2 }),
        makeTag({ product_id: 9, product_name: "Third", order: 3 }),
      ]);

      const names = screen
        .getAllByRole("listitem")
        .map((li) => within(li).getAllByText(/First|Second|Third/)[0].textContent);
      expect(names).toEqual(["First", "Second", "Third"]);
    });

    it("shows image, name and note for each product", () => {
      renderWidget([makeTag()]);

      const img = screen.getByRole("img", { name: "Gentle Cleanser" });
      expect(img).toHaveAttribute(
        "src",
        "http://api.test/media/products/thumbnails/cleanser.jpg"
      );
      expect(screen.getByText("Step 1: Cleanser")).toBeInTheDocument();
    });

    it("links each card to the SPA product route /product/:slug", () => {
      renderWidget([makeTag(), makeTag({ product_id: 2, product_slug: "vitamin-c-serum" })]);

      const hrefs = screen.getAllByRole("link").map((a) => a.getAttribute("href"));
      // The SPA route is /product/:slug (singular) — /products/... would be a 404.
      expect(hrefs).toEqual(["/product/gentle-cleanser", "/product/vitamin-c-serum"]);
    });

    it("isolates editor-written text with dir=auto (RTL page, Latin notes)", () => {
      renderWidget([makeTag()]);
      expect(screen.getByText("Step 1: Cleanser")).toHaveAttribute("dir", "auto");
      expect(screen.getByText("Gentle Cleanser")).toHaveAttribute("dir", "auto");
    });
  });

  describe("prices", () => {
    it("formats the Rial price from the API as Toman via formatToman()", () => {
      renderWidget([makeTag({ product_price: 299900 })]);

      // 299,900 Rial = 29,990 Toman — NOT "299,900" and not a dollar amount.
      expect(screen.getByText("29,990 تومان")).toBeInTheDocument();
      expect(screen.getByText(formatToman(299900))).toBeInTheDocument();
    });

    it("formats every card's price independently", () => {
      renderWidget([
        makeTag({ product_id: 1, product_price: 299900 }),
        makeTag({ product_id: 2, product_name: "Serum", product_price: 1250000 }),
      ]);

      expect(screen.getByText("29,990 تومان")).toBeInTheDocument();
      expect(screen.getByText("125,000 تومان")).toBeInTheDocument();
    });

    it("never renders a currency symbol other than the Toman unit", () => {
      const { container } = renderWidget([makeTag()]);
      expect(container.textContent).not.toMatch(/[$€£]|USD/);
    });
  });

  describe("a product with no price (no active variant → product_price null)", () => {
    it("keeps the card but shows an 'unavailable' label instead of a price", () => {
      renderWidget([makeTag({ product_price: null })]);

      const card = screen.getByRole("listitem");
      expect(within(card).getByText("Gentle Cleanser")).toBeInTheDocument();
      expect(within(card).getByRole("link")).toHaveAttribute("href", "/product/gentle-cleanser");
      expect(within(card).getByText(UNAVAILABLE)).toBeInTheDocument();
    });

    it("never renders a broken price (no 'null', 'NaN', 'undefined', dash or unit)", () => {
      for (const missing of [null, undefined]) {
        const { container, unmount } = renderWidget([makeTag({ product_price: missing })]);
        const text = container.textContent;
        expect(text).not.toMatch(/null|undefined|NaN/);
        expect(text).not.toContain("—"); // formatToman's empty marker
        expect(text).not.toContain("تومان"); // no unit without an amount
        unmount();
      }
    });

    it("only the unpriced card is marked unavailable; priced cards keep their price", () => {
      renderWidget([
        makeTag({ product_id: 1, product_price: 299900 }),
        makeTag({ product_id: 2, product_name: "Old Toner", product_price: null }),
      ]);

      const [priced, unpriced] = screen.getAllByRole("listitem");
      expect(within(priced).getByText("29,990 تومان")).toBeInTheDocument();
      expect(within(priced).queryByText(UNAVAILABLE)).not.toBeInTheDocument();
      expect(within(unpriced).getByText(UNAVAILABLE)).toBeInTheDocument();
    });
  });

  describe("optional fields", () => {
    it("renders no note line when the note is blank", () => {
      renderWidget([makeTag({ note: "" })]);
      // name + price only
      expect(screen.getByRole("listitem").querySelectorAll("p")).toHaveLength(2);
    });

    it("renders the note line when present", () => {
      renderWidget([makeTag()]);
      expect(screen.getByRole("listitem").querySelectorAll("p")).toHaveLength(3);
    });

    it("falls back to the placeholder image when the product has no thumbnail", () => {
      renderWidget([makeTag({ product_thumbnail: null })]);
      expect(screen.getByRole("img", { name: "Gentle Cleanser" })).toHaveAttribute("src", FALLBACK);
    });

    it("swaps to the placeholder if the thumbnail fails to load, without looping", () => {
      renderWidget([makeTag()]);
      const img = screen.getByRole("img", { name: "Gentle Cleanser" });

      fireEvent.error(img);
      expect(img.getAttribute("src")).toBe(FALLBACK);

      // Placeholder itself failing must not retrigger the swap forever.
      fireEvent.error(img);
      expect(img.getAttribute("src")).toBe(FALLBACK);
    });
  });

  describe("without tagged products", () => {
    it.each([
      ["an empty list", []],
      ["undefined (older API payload)", undefined],
      ["null", null],
    ])("renders nothing at all for %s", (_label, tags) => {
      const { container } = renderWidget(tags);

      // No empty shell: no section, no box, no heading.
      expect(container).toBeEmptyDOMElement();
      expect(screen.queryByRole("heading", { name: HEADING })).not.toBeInTheDocument();
      expect(screen.queryByTestId("shop-this-look")).not.toBeInTheDocument();
    });
  });
});
