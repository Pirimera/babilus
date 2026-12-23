import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';
import { installUiSdkDomStubs } from './src/testing';

installUiSdkDomStubs();

afterEach(cleanup);
