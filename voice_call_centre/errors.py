class CallCentreError(Exception):
    status = 400


class ValidationError(CallCentreError):
    status = 422


class NotFoundError(CallCentreError):
    status = 404


class ConflictError(CallCentreError):
    status = 409
