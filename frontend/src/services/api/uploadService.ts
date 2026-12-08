import { apiRequest } from './apiClient';
import { validatePolicyFile, FileValidationResult } from '@/utils/security';

export interface UploadResponse {
  id: string;
  filename: string;
  status: 'processing' | 'ready' | 'failed';
  pages?: number;
  chunks?: number;
  degraded?: string[];
  message?: string;
}

interface ServerUploadResponse {
  document_id?: string;
  file_name?: string;
  pages?: number;
  chunks?: number;
  status?: string;
  degraded?: string[];
}

export const uploadService = {
  async validateFile(file: File): Promise<FileValidationResult> {
    return validatePolicyFile(file);
  },

  async uploadPolicy(file: File): Promise<UploadResponse> {
    const formData = new FormData();
    formData.append('file', file);
    const res = await apiRequest<ServerUploadResponse>('/api/documents/upload', {
      method: 'POST',
      body: formData,
    });
    if (!res?.document_id) {
      throw {
        status: 502,
        message: 'The server did not return a document id. Nothing was indexed.',
      };
    }
    const degraded = Array.isArray(res.degraded) ? res.degraded : [];
    const ready = res.status === 'indexed';
    return {
      id: res.document_id,
      filename: res.file_name || file.name,
      status: ready ? 'ready' : 'failed',
      pages: res.pages ?? 0,
      chunks: res.chunks ?? 0,
      degraded,
      message: ready
        ? `${res.pages ?? 0} pages, ${res.chunks ?? 0} clauses indexed.`
        : 'The server accepted the file but did not index it.',
    };
  },
};
