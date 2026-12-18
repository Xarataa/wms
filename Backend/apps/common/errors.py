"""One error envelope, one stable code per business rule. Doc 02 §5.3, doc 04 §8.

    { "error": { "code": "POSITION_ALREADY_HELD",
                 "message":   "This position is being collected by Marco Rossi.",
                 "messageKa": "ამ პოზიციას აგროვებს Marco Rossi.",
                 "details":   { "holderName": "Marco Rossi" } } }

Both languages come from the server for domain errors, because only the server
knows the interpolated value: the holder's name, the excess quantity, the number
of units to put back on the shelf.

DRF's own error shapes vary by exception type; `exception_handler` below funnels
every one of them into this single envelope. A picker never sees a raw server
message.
"""

import logging

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf_exceptions
from rest_framework.response import Response

logger = logging.getLogger("wms.domain")

# code -> (http status, english, georgian). {placeholders} are filled from details.
ERROR_CATALOG: dict[str, tuple[int, str, str]] = {
    # --- picking -----------------------------------------------------------
    "POSITION_ALREADY_HELD": (
        409,
        "This position is being collected by {holderName}.",
        "ამ პოზიციას აგროვებს {holderName}.",
    ),  # BR-01
    "PICKER_ALREADY_HOLDING": (
        409,
        "You are already collecting another position.",
        "თქვენ უკვე გაქვთ აღებული სხვა პოზიცია.",
    ),  # BR-02
    "WRONG_DEPARTMENT": (
        403,
        "This position belongs to another department.",
        "ეს პოზიცია სხვა განყოფილებას ეკუთვნის.",
    ),  # BR-12
    "ORDER_ASSIGNED_TO_OTHER": (
        403,
        "This order is assigned to {assignedTo}.",
        "ეს შეკვეთა მინიჭებულია: {assignedTo}.",
    ),  # BR-13
    # The team is deliberately **not** interpolated into the sentence: the value
    # is `oils` / `parts`, and a raw identifier reaching a Georgian manager is a
    # defect this codebase has shipped before (doc 06 §5). It stays in `details`
    # for any screen that wants to render it properly.
    # BR-66. Aimed squarely at 1C: Windows-1251 holds Russian but **cannot
    # represent Georgian at all**, so a payload declared in it has already lost
    # every customer name before it reached us. Refused by name so their
    # developers are told what to change, rather than left with a decode error.
    "NON_UTF8_PAYLOAD": (
        400,
        "Send the body as UTF-8. Georgian cannot be represented in {charset}.",
        "გამოაგზავნეთ UTF-8-ით. ქართული {charset}-ში ვერ ჩაიწერება.",
    ),
    "ASSIGNEE_CANNOT_PICK_IT": (
        409,
        "{assignedTo} cannot pick anything in this order — it is another team's work.",
        "{assignedTo} ამ შეკვეთაში ვერაფერს მოაგროვებს — ეს სხვა გუნდის სამუშაოა.",
    ),  # BR-12, BR-13
    "WRONG_PRODUCT": (
        409,
        "This barcode belongs to a different product.",
        "ეს შტრიხკოდი სხვა პროდუქტისაა.",
    ),  # BR-03
    "OVER_QUANTITY": (
        409,
        "This pack is {excess} more than the order requires.",
        "ეს შეკვრა შეკვეთაზე {excess}-ით მეტია.",
    ),  # BR-40
    # BR-18: a shortage is *fewer* than the order needs. The number is forwarded
    # to 1C for an operator to act on, so this is the last place to catch a
    # keypad slip before it becomes a message to another company.
    "QTY_NOT_SHORT": (
        409,
        "That is not a shortage — the order needs {qtyRequired}. Scan the units instead.",
        "ეს არაა დეფიციტი — შეკვეთას სჭირდება {qtyRequired}. დაასკანერეთ ერთეულები.",
    ),
    "QTY_IS_ZERO": (
        409,
        "Nothing found is a not-found, not a shortage. Report it on the other tab.",
        "ვერაფერი იპოვეთ — ეს დეფიციტი არაა. დააფიქსირეთ მეორე ჩანართზე.",
    ),  # BR-15 against BR-18
    "UNKNOWN_BARCODE": (
        422,
        "This barcode is not in the catalog.",
        "ეს შტრიხკოდი კატალოგში არ არის.",
    ),  # BR-37
    "RENUMBER_CYCLE": (
        409,
        "These two articles already point at each other.",
        "ეს ორი არტიკული უკვე ერთმანეთზე მიუთითებს.",
    ),  # BR-89
    "BARCODE_ALREADY_BOUND": (
        409,
        "This barcode already belongs to article {article}.",
        "ეს შტრიხკოდი უკვე მიბმულია არტიკულზე {article}.",
    ),  # BR-80
    "NO_BARCODES": (
        422,
        "This product has no barcode in the catalog yet.",
        "ამ პროდუქტს ჯერ შტრიხკოდი არ აქვს.",
    ),  # BR-61
    "NOT_HOLDER": (
        403,
        "Someone else is collecting this position.",
        "ამ პოზიციას სხვა აგროვებს.",
    ),  # BR-01
    "POSITION_NOT_CLAIMABLE": (
        409,
        "This position cannot be collected right now.",
        "ამ პოზიციის აღება ამჟამად შეუძლებელია.",
    ),
    "READ_ONLY_VIEW": (
        403,
        "The all-items view is read-only.",
        "ყველა პოზიციის ხედი მხოლოდ სანახავია.",
    ),  # BR-55
    # --- shift and account -------------------------------------------------
    "NOT_CLOCKED_IN": (403, "Clock in first.", "ჯერ დაიწყეთ ცვლა."),  # BR-70
    "ACCOUNT_DEACTIVATED": (
        403,
        "This account is deactivated.",
        "ეს ანგარიში დეაქტივირებულია.",
    ),  # BR-86
    "MUST_CHANGE_PASSWORD": (
        403,
        "Change this password before continuing.",
        "განაგრძობამდე შეცვალეთ პაროლი.",
    ),
    "CANNOT_DEACTIVATE_SELF": (
        409,
        "You cannot deactivate your own account.",
        "საკუთარ ანგარიშს ვერ გათიშავთ.",
    ),  # BR-86
    "CANNOT_RESET_SELF": (
        409,
        "Change your own password from your profile instead.",
        "საკუთარი პაროლი პროფილიდან შეცვალეთ.",
    ),  # BR-95
    "LAST_MANAGER": (
        409,
        "This is the only manager account left. Create another one first.",
        "ეს ერთადერთი მენეჯერის ანგარიშია. ჯერ შექმენით სხვა.",
    ),  # BR-86
    "HOLDING_POSITION": (
        409,
        "Finish or release your current position before clocking out.",
        "ცვლის დასრულებამდე დაასრულეთ მიმდინარე პოზიცია.",
    ),  # BR-04
    "ALREADY_CLOCKED_IN": (409, "You are already clocked in.", "თქვენ უკვე ხართ ცვლაში."),
    "NOT_ON_SHIFT": (409, "You are not clocked in.", "თქვენ ცვლაში არ ხართ."),
    "INVALID_CREDENTIALS": (
        401,
        "Wrong username or password.",
        "მომხმარებელი ან პაროლი არასწორია.",
    ),
    "WRONG_PASSWORD": (400, "The current password is wrong.", "მიმდინარე პაროლი არასწორია."),
    # --- manager actions ---------------------------------------------------
    "COMMENT_REQUIRED": (400, "A comment is required.", "კომენტარი სავალდებულოა."),  # BR-16, BR-56
    "PHOTO_REQUIRED": (400, "A photo is required.", "ფოტო სავალდებულოა."),  # BR-29
    "REASON_REQUIRED": (400, "A reason is required.", "მიზეზი სავალდებულოა."),  # BR-29
    "DUPLICATE_ARTICLE": (
        409,
        "The same article appears twice in this order.",
        "ერთი და იგივე არტიკული შეკვეთაში ორჯერ გვხვდება.",
    ),  # BR-45
    "IMPORT_HAS_REJECTIONS": (
        409,
        "The file has rejected rows; nothing was imported.",
        "ფაილში არის უარყოფილი სტრიქონები — იმპორტი არ განხორციელდა.",
    ),  # BR-37
    # BR-37: the plan on screen is not the plan that would be written. Somebody
    # changed a barcode between the check and the confirmation, so the list of
    # codes changing hands is no longer the one that was approved.
    "IMPORT_PLAN_CHANGED": (
        409,
        "The catalogue changed since you checked this file. Check it again before applying.",
        "ფაილის შემოწმების შემდეგ კატალოგი შეიცვალა. გადაამოწმეთ თავიდან.",
    ),
    "PHOTO_PURGED": (
        410,
        "This photo was deleted after {days} days.",
        "ფოტო წაშლილია {days} დღის შემდეგ.",
    ),  # BR-79
    "ALREADY_DISMISSED": (
        409,
        "This item was already found to be undamaged.",
        "ეს ერთეული უკვე ვარგისად იქნა მიჩნეული.",
    ),
    "ALREADY_WRITTEN_OFF": (
        409,
        "This item is already written off.",
        "ეს ერთეული უკვე ჩამოწერილია.",
    ),  # BR-56
    "COMMENT_UNCHANGED": (
        409,
        "This was already forwarded with the same comment. Edit it to send an update.",
        "უკვე გადაგზავნილია იმავე კომენტარით. განახლების გასაგზავნად შეცვალეთ ტექსტი.",
    ),  # BR-87
    "ALREADY_RESOLVED": (
        409,
        "This report is already resolved.",
        "ეს შეტყობინება უკვე დახურულია.",
    ),  # BR-17
    "SCAN_NOT_EDITABLE": (
        403,
        "A completed scan cannot be changed. Correct it in 1C.",
        "დასრულებული სკანირება არ იცვლება. შეასწორეთ 1C-ში.",
    ),  # BR-32
    # --- integration -------------------------------------------------------
    "ONEC_UNAVAILABLE": (503, "1C is unreachable right now.", "1C ამჟამად მიუწვდომელია."),  # BR-82
    "INVALID_SIGNATURE": (
        401,
        "Invalid request signature.",
        "მოთხოვნის ხელმოწერა არასწორია.",
    ),  # BR-66
    "IDEMPOTENCY_KEY_REQUIRED": (
        400,
        "X-Idempotency-Key is required.",
        "X-Idempotency-Key სავალდებულოა.",
    ),  # BR-64
    "UNKNOWN_EVENT_TYPE": (400, "Unknown event type.", "უცნობი მოვლენის ტიპი."),
    # --- generic -----------------------------------------------------------
    "VALIDATION_ERROR": (400, "The request is not valid.", "მოთხოვნა არასწორია."),
    "NOT_AUTHENTICATED": (401, "Sign in first.", "გაიარეთ ავტორიზაცია."),
    "FORBIDDEN": (403, "You are not allowed to do that.", "ამის უფლება არ გაქვთ."),
    "NOT_FOUND": (404, "Not found.", "ვერ მოიძებნა."),
    "RATE_LIMITED": (
        429,
        "Too many attempts. Try again later.",
        "ბევრი მცდელობა. სცადეთ მოგვიანებით.",
    ),
    "INTERNAL_ERROR": (500, "Something went wrong.", "დაფიქსირდა შეცდომა."),
    # The PDF renderer needs GTK system libraries that are absent on some
    # machines. The JSON and spreadsheet reports keep working, so this is 501
    # "not implemented here" rather than a failure of the report itself.
    "PDF_RENDERER_UNAVAILABLE": (
        501,
        "PDF export is unavailable on this server. The spreadsheet export works.",
        "PDF-ის ექსპორტი ამ სერვერზე მიუწვდომელია. ცხრილის ექსპორტი მუშაობს.",
    ),
}


class WmsError(Exception):
    """A business-rule rejection, raised in `services.py` and rendered by the handler.

    Deliberately framework-free: the service layer never imports DRF.
    """

    def __init__(self, code: str, details: dict | None = None, *, status: int | None = None):
        if code not in ERROR_CATALOG:  # a typo must fail loudly, not ship a blank message
            raise KeyError(f"Unknown error code: {code}")
        self.code = code
        self.details = details or {}
        catalog_status, message_en, message_ka = ERROR_CATALOG[code]
        self.status = status or catalog_status
        self.message = _interpolate(message_en, self.details)
        self.message_ka = _interpolate(message_ka, self.details)
        super().__init__(f"{code}: {self.message}")

    def as_envelope(self) -> dict:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "messageKa": self.message_ka,
                "details": self.details,
            }
        }


def _interpolate(template: str, details: dict) -> str:
    try:
        return template.format(**details)
    except (KeyError, IndexError):  # a missing placeholder must not hide the error
        return template


def envelope(code: str, details: dict | None = None) -> dict:
    return WmsError(code, details).as_envelope()


def exception_handler(exc, context):
    """DRF exception hook: every failure leaves through the one envelope."""
    # Imported here, not at module scope: DRF resolves DEFAULT_PERMISSION_CLASSES
    # while `rest_framework.views` is still initialising, and a top-level import
    # would close that cycle.
    from rest_framework.views import exception_handler as drf_exception_handler

    if isinstance(exc, WmsError):
        # doc 04 §9: every domain rejection is logged with its code, which is
        # what makes OVER_QUANTITY frequency per picker measurable (risk R-12).
        logger.info("domain_rejection code=%s details=%s", exc.code, exc.details)
        return Response(exc.as_envelope(), status=exc.status)

    if isinstance(exc, Http404):
        return Response(envelope("NOT_FOUND"), status=404)

    # A bare `Model.objects.get()` on an id the caller invented raises
    # `DoesNotExist`, which DRF does not handle — it escaped as a 500 and, under
    # DEBUG, as a stack trace. Services should raise `WmsError` themselves; this
    # is the net beneath them, so a missed one degrades to 404 rather than
    # crashing the endpoint.
    if isinstance(exc, ObjectDoesNotExist):
        logger.warning("unhandled DoesNotExist: %s", exc)
        return Response(envelope("NOT_FOUND"), status=404)

    if isinstance(exc, DjangoPermissionDenied):
        return Response(envelope("FORBIDDEN"), status=403)

    if isinstance(exc, drf_exceptions.ValidationError):
        return Response(envelope("VALIDATION_ERROR", {"fields": exc.detail}), status=400)

    if isinstance(exc, (drf_exceptions.NotAuthenticated, drf_exceptions.AuthenticationFailed)):
        return Response(envelope("NOT_AUTHENTICATED"), status=401)

    if isinstance(exc, drf_exceptions.PermissionDenied):
        return Response(envelope("FORBIDDEN"), status=403)

    if isinstance(exc, drf_exceptions.Throttled):
        return Response(envelope("RATE_LIMITED", {"retryAfter": exc.wait}), status=429)

    if isinstance(exc, drf_exceptions.NotFound):
        return Response(envelope("NOT_FOUND"), status=404)

    response = drf_exception_handler(exc, context)
    if response is not None:  # MethodNotAllowed, UnsupportedMediaType, ...
        return Response(
            envelope("VALIDATION_ERROR", {"detail": str(exc)}), status=response.status_code
        )
    return None  # unknown -> re-raised, logged, 500
