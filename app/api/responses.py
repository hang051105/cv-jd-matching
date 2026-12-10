from fastapi.encoders import jsonable_encoder


def view(document, *, exclude=None):
    if document is None:
        return None
    return jsonable_encoder(document.model_dump(mode='json', exclude=(exclude or set()) | {'workflow_token', 'management_token', 'provisioning_token', 'update_token_hash', 'tracking_token_hash'}))
