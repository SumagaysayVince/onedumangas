from django.utils.translation import gettext as _

from .report_notifications import visible_report_notifications


def staff_report_notifications(request):
    user = request.user
    if not user.is_authenticated or user.role not in ('admin', 'barangay'):
        return {}
    return {'unread_report_notifications': visible_report_notifications(user).filter(is_read=False).count()}


def localized_ui_text(request):
    return {'ui_text': {
        'mapType': _('Map type'),
        'streetMap': _('Street'),
        'satelliteMap': _('Satellite'),
        'searching': _('Searching...'),
        'chooseMapLocation': _('Choose a result to pin it on the map.'),
        'locating': _('Locating...'),
        'mapUnavailable': _('The map could not be loaded. You can still describe the location above.'),
        'invalidMapPin': _('This pin is invalid. Choose a new location or clear the pin.'),
        'locationPinned': _('Location pinned:'),
        'reportLocation': _('Report location'),
        'locationNotFound': _('No mapped location found. Try a nearby landmark or place the pin on the map.'),
        'locationSearchFailed': _('Location search failed. Please try again.'),
        'locationUnsupported': _('Your browser does not support location services.'),
        'locationDenied': _('Location permission was denied. Please allow location access in your browser.'),
        'locationUndetermined': _('Your location could not be determined.'),
        'locationTimedOut': _('Location request timed out. Please try again.'),
        'locationFailed': _('Could not get your current location.'),
        'navigation': _('Navigation'),
        'openNavigation': _('Open navigation menu'),
        'closeNavigation': _('Close navigation menu'),
        'menu': _('Menu'),
        'closeMenu': _('Close menu'),
        'switchToLight': _('Switch to light mode'),
        'switchToDark': _('Switch to dark mode'),
        'light': _('Light mode'),
        'dark': _('Dark mode'),
        'deleteItem': _('Delete this item?'),
        'reports': _('Reports'),
        'reportCountOne': _('report'),
        'reportCountMany': _('reports'),
        'submitted': _('Submitted'),
        'resolved': _('Resolved'),
    }}
