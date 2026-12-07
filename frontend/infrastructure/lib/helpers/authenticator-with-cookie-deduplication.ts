import { CloudFrontRequestEvent, CloudFrontRequestResult } from 'aws-lambda';
import { AuthenticatorInterface } from 'cognito-at-edge';

interface Cookie {
  name: string,
  value: string,
}

// cognito-at-edge does not export its cookie helpers publicly; same RFC 6265 behaviour kept here.
const decodeUriSequences = (str: string) => str.replace(/(?:%[\dA-Fa-f]{2})+/gu, decodeURIComponent);

const encodeName = (str: string) => str
  .replace(/[^\x21\x23\x24\x26\x27\x2A\x2B\x2D\x2E\x30-\x39\x41-\x5A\x5E-\x7A\x7C\x7E]+/gu, encodeURIComponent)
  .replace(/[()]/gu, s => `%${s.charCodeAt(0).toString(16).toUpperCase()}`);

const parseCookies = (cookiesString: string): Cookie[] => cookiesString
  .split(';')
  .filter(c => c.includes('='))
  .map(c => {
    const i = c.indexOf('=');
    return { name: decodeUriSequences(c.substring(0, i).trim()), value: decodeUriSequences(c.substring(i + 1).trim()) };
  });

const serializeExpiredCookie = (name: string, expires: Date) =>
  [`${encodeName(name)}=`, 'Path=/', `Expires=${expires.toUTCString()}`, 'Secure'].join('; ');

interface AuthenticatorWithCookieDeduplicationProps {
  userPoolAppId: string,
}

class AuthenticatorWithCookieDeduplication implements AuthenticatorInterface {

  private readonly _cookieBase: string;

  constructor(
    private readonly _inner: AuthenticatorInterface,
    private readonly _props: AuthenticatorWithCookieDeduplicationProps,
  ) {
    this._cookieBase = `CognitoIdentityServiceProvider.${this._props.userPoolAppId}.`;
  }

  public static decorate(inner: AuthenticatorInterface, props: AuthenticatorWithCookieDeduplicationProps): AuthenticatorInterface {
    return new AuthenticatorWithCookieDeduplication(inner, props);
  }

  async handle(event: CloudFrontRequestEvent): Promise<CloudFrontRequestResult> {
    const { request } = event.Records[0].cf;
    const domain = request.headers.host[0].value;

    if (request.headers.cookie) {
      const cookiesToReset = this._getCookiesToReset(request.headers.cookie);

      if (cookiesToReset.length > 1) {
        return {
          status: '302',
          headers: {
            location: [{
              key: 'Location',
              value: request.uri,
            }],
            // eslint-disable-next-line @typescript-eslint/naming-convention
            'cache-control': [{
              key: 'Cache-Control',
              value: 'no-cache, no-store, max-age=0, must-revalidate',
            }],
            pragma: [{
              key: 'Pragma',
              value: 'no-cache',
            }],
            // eslint-disable-next-line @typescript-eslint/naming-convention
            'set-cookie': cookiesToReset.map(x => ({
              key: 'Set-Cookie',
              value: serializeExpiredCookie(x.name, new Date(Date.now() - 864e+5))
            }))
          },
        };
      }
    }

    return this._inner.handle(event);
  }

  private _getCookiesToReset(cookieHeader: Array<{
    key?: string | undefined,
    value: string,
  }>) {
    const cookies = cookieHeader.flatMap(h => parseCookies(h.value));

    const cookiesToReset = [
      ...this._getIdTokenCookiesToReset(cookies),
      ...this._getAccessTokenCookiesToReset(cookies),
      ...this._getRefreshTokenCookiesToReset(cookies),
      ...this._getTokenScopesCookiesToReset(cookies),
    ];

    return cookiesToReset;
  }

  private _getIdTokenCookiesToReset(cookies: Cookie[]) {
    const tokenCookieNamePostfixIdToken = '.idToken';
    const idTokenCookies = this._getCookiesWithPostfix(cookies, tokenCookieNamePostfixIdToken);
    return idTokenCookies.length > 1 ? idTokenCookies : [];
  }

  private _getAccessTokenCookiesToReset(cookies: Cookie[]) {
    const tokenCookieNamePostfixAccessToken = '.accessToken';
    const accessTokenCookies = this._getCookiesWithPostfix(cookies, tokenCookieNamePostfixAccessToken);
    return accessTokenCookies.length > 1 ? accessTokenCookies : [];
  }

  private _getRefreshTokenCookiesToReset(cookies: Cookie[]) {
    const tokenCookieNamePostfixRefreshToken = '.refreshToken';
    const refreshTokenCookies = this._getCookiesWithPostfix(cookies, tokenCookieNamePostfixRefreshToken);
    return refreshTokenCookies.length > 1 ? refreshTokenCookies : [];
  }

  private _getTokenScopesCookiesToReset(cookies: Cookie[]) {
    const tokenCookieNamePostfixTokenScopes = '.tokenScopesString';
    const tokenScopeCookies = this._getCookiesWithPostfix(cookies, tokenCookieNamePostfixTokenScopes);
    return tokenScopeCookies.length > 1 ? tokenScopeCookies : [];
  }

  private _getCookiesWithPostfix(cookies: Cookie[], postfix: string): Cookie[] {
    return cookies.filter(x => x.name.startsWith(this._cookieBase) && x.name.endsWith(postfix));
  }
}

export { AuthenticatorWithCookieDeduplication };
