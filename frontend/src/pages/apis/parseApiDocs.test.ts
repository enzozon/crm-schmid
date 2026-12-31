import { describe, expect, it } from 'vitest';
import { parseApisAnchor } from './parseApiDocs';

describe('parseApisAnchor', () => {
  it.each([
    ['/apis', '#/apis/%ZZ/post-auth-login'],
    ['/apis', '#/apis/auth/%E0%A4%A'],
    ['/apis/auth/%ZZ', ''],
    ['/apis/auth', '#%ZZ'],
    ['/apis', '#auth/%ZZ'],
  ])('ignora codificação inválida em %s%s', (pathname, hash) => {
    expect(parseApisAnchor(pathname, hash)).toEqual({ moduleSlug: null, routeSlug: null });
  });

  it.each([
    ['/apis', '#/apis/%41uth/post-auth-login'],
    ['/apis/%41uth/post-auth-login', ''],
    ['/apis/%41uth', '#post-auth-login'],
    ['/apis', '#%41uth/post-auth-login'],
  ])('preserva a âncora válida em %s%s', (pathname, hash) => {
    expect(parseApisAnchor(pathname, hash)).toEqual({
      moduleSlug: 'auth',
      routeSlug: 'post-auth-login',
    });
  });
});
