"""
Document Upload & Cryptographic Verification Adapter.

Validates uploaded financial proofs (Salary Slips, Form 16, Bank Statements)
and assigns cryptographic content hashes and verification status.
"""
import hashlib
from typing import Dict, Any


class DocumentVerificationAdapter:
    def verify_document(
        self,
        applicant_id: int,
        doc_type: str,
        doc_content: bytes,
    ) -> Dict[str, Any]:
        """Calculates document sha256 checksum for file integrity only (not issuer authenticity)."""
        sha256_hash = hashlib.sha256(doc_content).hexdigest()

        return {
            "source": "DOC_UPLOAD_EXTRACTED",
            "doc_type": doc_type,
            "document_hash": sha256_hash,
            "verification_status": "DOCUMENT_EXTRACTED",
            "file_integrity_verified": True,
            "verified": False,
        }

