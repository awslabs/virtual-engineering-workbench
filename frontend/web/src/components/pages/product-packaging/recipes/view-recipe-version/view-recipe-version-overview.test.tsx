import React from 'react';
import { render, screen } from '@testing-library/react';
import { RecoilRoot } from 'recoil';
import { describe, it, expect } from 'vitest';
import { RecipeVersion } from '../../../../../services/API/proserve-wb-packaging-api';
import { ViewRecipeVersionOverview } from './view-recipe-version-overview';

function recipeVersion(overrides: Partial<RecipeVersion>): RecipeVersion {
  return {
    recipeId: 'reci-1',
    recipeVersionId: 'vers-1',
    recipeComponentsVersions: [],
    recipeVersionDescription: 'desc',
    recipeVersionName: '1.0.0-rc.1',
    recipeVersionVolumeSize: '100',
    status: 'FAILED',
    createDate: '2026-11-20T12:00:00Z',
    createdBy: 'u-1',
    lastUpdateDate: '2026-11-20T12:00:00Z',
    lastUpdatedBy: 'u-1',
    ...overrides,
  } as RecipeVersion;
}

const REASON = 'DomainException: No subnet with free IPs';

function renderOverview(version: RecipeVersion) {
  render(
    <RecoilRoot>
      <ViewRecipeVersionOverview recipeVersion={version} recipeVersionLoading={false} />
    </RecoilRoot>
  );
}

describe('ViewRecipeVersionOverview', () => {
  it('shows why a failed version failed', () => {
    renderOverview(recipeVersion({ statusReason: REASON }));

    expect(screen.getByText(REASON)).toBeTruthy();
  });

  it('shows no reason once the version is validated', () => {
    renderOverview(recipeVersion({ status: 'VALIDATED', statusReason: REASON }));

    expect(screen.queryByText(REASON)).toBeNull();
  });
});
