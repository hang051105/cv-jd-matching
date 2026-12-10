import '@testing-library/jest-dom/vitest';
import {cleanup,configure} from '@testing-library/react';
import {afterEach,beforeEach,vi} from 'vitest';
// Await real lazy-route imports on constrained desktop/Docker hosts. This is
// DOM readiness, not a product latency assertion; keep every assertion intact.
configure({asyncUtilTimeout:5000});
afterEach(()=>{cleanup();sessionStorage.clear();vi.restoreAllMocks();vi.unstubAllGlobals();});
HTMLDialogElement.prototype.showModal=function(){this.setAttribute('open','');};
HTMLDialogElement.prototype.close=function(){this.removeAttribute('open');};

// jsdom's native FormData reads its internal FileList, while user-event exposes
// the uploaded list on the input. Bridge only that DOM limitation in tests.
const NativeFormData = globalThis.FormData;
class TestFormData extends NativeFormData {
  constructor(form?: HTMLFormElement) {
    super(form);
    form?.querySelectorAll<HTMLInputElement>('input[type="file"]').forEach(input => {
      if(input.files?.length) {
        this.delete(input.name);
        Array.from(input.files).forEach(file=>this.append(input.name,file));
      }
    });
  }
}
beforeEach(()=>vi.stubGlobal('FormData',TestFormData));
