// src/__tests__/RegisterRedirect.test.jsx
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';

import RegisterRedirect from '../components/RegisterRedirect';

const Where = () => {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{pathname + search}</div>;
};

const renderAt = (url) =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/register" element={<RegisterRedirect />} />
        <Route path="/login" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );

describe('RegisterRedirect', () => {
  it('forwards a shared referral link to the register form, keeping the code', () => {
    renderAt('/register?ref=REF000042');
    expect(screen.getByTestId('where')).toHaveTextContent('/login?mode=register&ref=REF000042');
  });

  it('goes to the plain register form when there is no code', () => {
    renderAt('/register');
    expect(screen.getByTestId('where')).toHaveTextContent('/login?mode=register');
    expect(screen.getByTestId('where')).not.toHaveTextContent('ref=');
  });

  it('ignores a blank ref', () => {
    renderAt('/register?ref=%20');
    expect(screen.getByTestId('where')).not.toHaveTextContent('ref=');
  });

  it('url-encodes whatever the link carried', () => {
    renderAt('/register?ref=REF%26x%3D1');
    expect(screen.getByTestId('where')).toHaveTextContent('ref=REF%26x%3D1');
  });
});
