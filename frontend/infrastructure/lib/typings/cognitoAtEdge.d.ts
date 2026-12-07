// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
/* eslint max-classes-per-file: "off" */

type AuthenticatorLogLevel = 'fatal' | 'error' | 'warn' | 'info' | 'debug' | 'trace' | 'silent';

type SameSite = 'Strict' | 'Lax' | 'None';

type AuthenticatorParams = {
  region: string,
  userPoolId: string,
  userPoolAppId: string,
  userPoolDomain: string,
  cookieExpirationDays?: number,
  logLevel?: AuthenticatorLogLevel,
  sameSite?: SameSite,
  disableCookieDomain?: boolean,
};

declare module 'cognito-at-edge' {
  import { CloudFrontRequestEvent, CloudFrontRequestResult } from 'aws-lambda';

  export interface AuthenticatorInterface {
    handle(event: CloudFrontRequestEvent): Promise<CloudFrontRequestResult>,
  }

  export class Authenticator implements AuthenticatorInterface {
    constructor(params: AuthenticatorParams);

    handle(event: CloudFrontRequestEvent): Promise<CloudFrontRequestResult>;
  }
}
