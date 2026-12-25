import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Link, matchPath, navigate, useLocation } from "./router";

function Where() {
  const { pathname, search } = useLocation();
  return <p data-testid="where">{pathname + (search.size ? `?${search}` : "")}</p>;
}

afterEach(() => window.history.replaceState(null, "", "/"));

describe("matchPath", () => {
  it("extracts named parameters", () => {
    expect(matchPath("/w/:workspaceId/settings", "/w/abc/settings")).toEqual({ workspaceId: "abc" });
    expect(matchPath("/w/:workspaceId", "/w/a%20b")).toEqual({ workspaceId: "a b" });
  });

  it("rejects different shapes", () => {
    expect(matchPath("/w/:workspaceId", "/w/abc/settings")).toBeNull();
    expect(matchPath("/w/:workspaceId/settings", "/x/abc/settings")).toBeNull();
  });
});

describe("navigation", () => {
  it("updates subscribers on navigate and on browser back", () => {
    render(<Where />);
    act(() => navigate("/login?next=%2Fw%2F1"));
    expect(screen.getByTestId("where")).toHaveTextContent("/login?next=%2Fw%2F1");
    act(() => navigate("/register"));
    expect(screen.getByTestId("where")).toHaveTextContent("/register");
    act(() => {
      window.history.replaceState(null, "", "/login");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(screen.getByTestId("where")).toHaveTextContent("/login");
  });

  it("Link navigates in place on a plain click but not on modified clicks", () => {
    render(
      <>
        <Link to="/invitations">Invitations</Link>
        <Where />
      </>,
    );
    const link = screen.getByRole("link", { name: "Invitations" });
    expect(link).toHaveAttribute("href", "/invitations");
    fireEvent.click(link, { ctrlKey: true });
    expect(screen.getByTestId("where")).toHaveTextContent("/");
    fireEvent.click(link);
    expect(screen.getByTestId("where")).toHaveTextContent("/invitations");
  });
});
