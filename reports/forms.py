from django.utils.translation import gettext_lazy as _
from django import forms
from django.contrib.auth.forms import UserCreationForm, PasswordChangeForm, SetPasswordForm
from django.core.exceptions import ValidationError
from django.db.models import Value
from django.db.models.functions import Lower, Trim
from .barangay_boundaries import locate_barangay
from .models import ACCOUNT_EMAIL_IN_USE, User, Report, Announcement, BarangayResolution
from .report_workflow import ADMIN_NEXT_STATUS, report_version
from .resolution_workflow import resolution_version


class PesoDecimalField(forms.DecimalField):
    def to_python(self, value):
        if isinstance(value, str):
            for token in ('\u20b1', 'PHP', 'Php', 'php', ','):
                value = value.replace(token, '')
            value = value.strip()
        return super().to_python(value)


BARANGAYS = [
    'Aurora-del Pilar (Poblacion)',
    'Bacay',
    'Bacong',
    'Balabag',
    'Balud',
    'Bantud',
    'Bantud Fabrica',
    'Baras',
    'Barasan',
    'Bolilao',
    'Buenaflor-Embarcadero (Poblacion)',
    'Burgos-Regidor (Poblacion)',
    'Calao',
    'Cali',
    'Cansilayan',
    'Capaliz',
    'Cayos',
    'Compayan',
    'Dacutan',
    'Ermita',
    'Ilaya 1st',
    'Ilaya 2nd',
    'Ilaya 3rd',
    'Jardin',
    'J.M. Basa-Mabini Bonifacio (Poblacion)',
    'Lacturan',
    'Lopez Jaena-Rizal (Poblacion)',
    'Managuit',
    'Maquina',
    'Nanding Lopez',
    'Pagdugue',
    'Paloc Bigque',
    'Paloc Sool',
    'Patlad',
    'PD Monfort North (Lublub)',
    'PD Monfort South (Guinsampanan)',
    'Pulao',
    'Rosario',
    'Sapao',
    'Sulangan',
    'Tabucan',
    'Talusan',
    'Tambobo',
    'Tamboilan',
    'Victorias',
]
BARANGAY_CHOICES = [('', _('Select a barangay'))] + [(barangay, barangay) for barangay in BARANGAYS]
MUNICIPALITY_WIDE = Announcement.MUNICIPALITY_WIDE
ANNOUNCEMENT_BARANGAY_CHOICES = [
    ('', _('Select coverage')),
    (MUNICIPALITY_WIDE, _('Municipality-wide / All Barangays')),
] + [(barangay, barangay) for barangay in BARANGAYS]


class AccountEmailFormMixin:
    def clean_email(self):
        email = self.cleaned_data['email']
        if not email or (self.instance.pk and email.lower() == self.instance.email.strip().lower()):
            return email

        owners = User.objects.alias(email_key=Lower(Trim('email'))).exclude(pk=self.instance.pk)
        if owners.filter(email_key=Lower(Value(email))).exists():
            raise ValidationError(ACCOUNT_EMAIL_IN_USE, code='unique')
        return email


class RegisterForm(AccountEmailFormMixin, UserCreationForm):
    email      = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=50, required=True)
    last_name  = forms.CharField(max_length=50, required=True)
    phone      = forms.CharField(max_length=20, required=False)
    receive_email_notifications = forms.BooleanField(required=False, initial=True)

    class Meta:
        model  = User
        fields = ['username', 'first_name', 'last_name', 'email', 'phone',
                  'receive_email_notifications', 'password1', 'password2']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            if isinstance(f.widget, forms.CheckboxInput):
                f.widget.attrs.update({'class': 'form-check-input'})
            else:
                f.widget.attrs.update({'class': 'form-control'})
        self.fields['first_name'].widget.attrs['autocomplete'] = 'given-name'
        self.fields['last_name'].widget.attrs['autocomplete'] = 'family-name'
        self.fields['username'].widget.attrs['autocomplete'] = 'username'
        self.fields['email'].widget.attrs.update({'autocomplete': 'email', 'inputmode': 'email'})
        self.fields['phone'].widget.attrs.update({'autocomplete': 'tel', 'inputmode': 'tel'})

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = 'citizen'
        user.receive_email_notifications = self.cleaned_data.get('receive_email_notifications', True)
        if commit:
            user.save()
        return user


class LoginForm(forms.Form):
    username = forms.CharField(widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Enter your username'), 'autocomplete': 'username'}))
    password = forms.CharField(strip=False, widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': _('Enter your password'), 'autocomplete': 'current-password'}))


ADMIN_USER_FIELDS = (
    'username', 'first_name', 'last_name', 'email', 'phone', 'role',
    'barangay',
)


class AdminUserFieldsMixin(AccountEmailFormMixin):
    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].required = True
        self.fields['phone'].label = _('Phone')
        self.fields['barangay'] = forms.ChoiceField(
            choices=[('', _('Not assigned'))] + BARANGAY_CHOICES[1:],
            required=False,
            help_text=_('Required for Barangay Official accounts.'),
        )
        self.fields['role'].label = _('Account role')
        self.fields['role'].choices = [choice for choice in User.ROLE_CHOICES if choice[0] != 'citizen']
        for field in self.fields.values():
            field.widget.attrs['class'] = (
                'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-control'
            )
        if actor and self.instance.pk == actor.pk:
            self.fields['role'].disabled = True
            self.fields['role'].help_text = _('Another LGU Admin must change your office role.')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('role') == 'barangay':
            if not cleaned.get('barangay'):
                self.add_error('barangay', _('Select a barangay for this official.'))
        else:
            cleaned['barangay'] = ''
        return cleaned


class AdminUserCreateForm(AdminUserFieldsMixin, UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = [
            ('', _('Choose account type')),
            ('admin', _('LGU Admin')),
            ('barangay', _('Barangay Official')),
            ('mayor', _('Office of the Mayor')),
        ]
        self.fields['role'].label = _('Account type')
        self.fields['role'].initial = ''
        self.initial['role'] = ''

    class Meta:
        model = User
        fields = ADMIN_USER_FIELDS + ('password1', 'password2')


class AdminUserEditForm(AdminUserFieldsMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ADMIN_USER_FIELDS


class ProfileForm(AccountEmailFormMixin, forms.ModelForm):
    current_password = forms.CharField(strip=False, widget=forms.PasswordInput, label=_('Current password'))

    class Meta:
        model = User
        fields = ('username', 'first_name', 'last_name', 'email', 'phone', 'receive_email_notifications')
        labels = {
            'phone': _('Phone'),
            'receive_email_notifications': _('Receive email notifications'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('first_name', 'last_name', 'email'):
            self.fields[name].required = True
        for field in self.fields.values():
            field.widget.attrs['class'] = (
                'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-control'
            )

    def clean_current_password(self):
        password = self.cleaned_data['current_password']
        if not self.instance.check_password(password):
            raise forms.ValidationError(_('Enter your current password to save account changes.'))
        return password


class AccountSupportForm(forms.Form):
    reason = forms.CharField(
        max_length=500, label=_('Reason for this support request'),
        help_text=_('Record a support reference or reason. Do not include passwords or sensitive report details.'),
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )


class AccountStatusForm(AccountSupportForm):
    expected_active = forms.TypedChoiceField(choices=(('true', _('Active')), ('false', _('Suspended'))),
        coerce=lambda value: value == 'true', widget=forms.HiddenInput)


class PasswordOnlySaveMixin:
    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save(update_fields=['password'])
        return user


class OwnPasswordChangeForm(PasswordOnlySaveMixin, PasswordChangeForm):
    pass


class RecoverySetPasswordForm(PasswordOnlySaveMixin, SetPasswordForm):
    pass


class ReportCoordinatesFormMixin:
    def clean(self):
        cleaned_data = super().clean()
        if 'latitude' not in cleaned_data or 'longitude' not in cleaned_data:
            return cleaned_data

        latitude = cleaned_data['latitude']
        longitude = cleaned_data['longitude']
        if latitude == longitude == 0:
            cleaned_data['latitude'] = None
            cleaned_data['longitude'] = None
        elif (latitude is None) != (longitude is None):
            missing_field = 'latitude' if latitude is None else 'longitude'
            self.add_error(missing_field, _('The map pin is incomplete. Choose a new location or clear the pin.'))

        if latitude is not None and not -90 <= latitude <= 90:
            self.add_error('latitude', _('Latitude must be between -90 and 90.'))
        if longitude is not None and not -180 <= longitude <= 180:
            self.add_error('longitude', _('Longitude must be between -180 and 180.'))
        return cleaned_data


class ReportCategoryFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [('', _('Choose a category')), *Report.CATEGORY_CHOICES]
        legacy_labels = dict(Report.LEGACY_CATEGORY_CHOICES)
        if self.instance.pk and self.instance.category in legacy_labels:
            choices.append((self.instance.category, legacy_labels[self.instance.category]))
        self.fields['category'].choices = choices
        self.category_guide = Report.category_guide()


class ReportAdminForm(ReportCoordinatesFormMixin, ReportCategoryFormMixin, forms.ModelForm):
    class Meta:
        model = Report
        fields = '__all__'


class BarangayLookupForm(ReportCoordinatesFormMixin, forms.Form):
    latitude = forms.DecimalField()
    longitude = forms.DecimalField()
    location_accuracy = forms.FloatField(required=False, min_value=0)


class ReportLocationForm(ReportCoordinatesFormMixin, ReportCategoryFormMixin, forms.ModelForm):
    latitude  = forms.DecimalField(widget=forms.HiddenInput(), required=False)
    longitude = forms.DecimalField(widget=forms.HiddenInput(), required=False)
    location_accuracy = forms.FloatField(widget=forms.HiddenInput(), required=False, min_value=0)
    barangay_detected = forms.BooleanField(widget=forms.HiddenInput(), required=False)
    require_barangay = False

    def clean(self):
        cleaned_data = super().clean()
        if 'barangay' not in cleaned_data:
            return cleaned_data
        if cleaned_data['barangay_detected']:
            cleaned_data['barangay'] = ''
        if cleaned_data['barangay']:
            return cleaned_data

        latitude = cleaned_data.get('latitude')
        longitude = cleaned_data.get('longitude')
        if latitude is not None and longitude is not None:
            match = locate_barangay(latitude, longitude, cleaned_data.get('location_accuracy'))
            if match.barangay:
                cleaned_data['barangay'] = match.barangay
                return cleaned_data

        if self.require_barangay:
            self.add_error('barangay', ValidationError(
                _('Choose a barangay or place the pin clearly inside one.'), code='required',
            ))
        return cleaned_data


class ReportForm(ReportLocationForm):
    barangay  = forms.ChoiceField(
        choices=BARANGAY_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )

    class Meta:
        model  = Report
        fields = ['title', 'description', 'category',
                  'photo', 'location_name', 'barangay', 'latitude', 'longitude']
        widgets = {
            'title':         forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Brief title of the issue')}),
            'description':   forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': _('Describe the issue in detail...')}),
            'category':      forms.Select(attrs={'class': 'form-control'}),
            # Mobile photo pickers can remove GPS metadata when accept="image/*".
            'photo':         forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': False}),
            'location_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('e.g. Near the market, Purok 3')}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].empty_label = _('Choose a category')
        self.fields['location_name'].required = False
        self.fields['barangay'].required = False
        self.fields['photo'].required = False


class GuestReportForm(ReportLocationForm):
    require_barangay = True
    barangay  = forms.ChoiceField(
        label=_('Barangay'),
        choices=BARANGAY_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-control', 'required': True}),
    )

    class Meta:
        model  = Report
        fields = ['barangay', 'title', 'category', 'description',
                  'photo', 'location_name', 'latitude', 'longitude']
        labels = {
            'title': _('Report title'),
            'category': _('Category'),
            'description': _('Description'),
            'photo': _('Supporting image'),
            'location_name': _('Location description'),
        }
        widgets = {
            'title':         forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Give your concern a short, clear title')}),
            'category':      forms.Select(attrs={'class': 'form-control'}),
            'description':   forms.Textarea(attrs={'class': 'form-control', 'rows': 5, 'placeholder': _('Describe what happened, when you noticed it, and who is affected.')}),
            'photo':         forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': False}),
            'location_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Landmark, street, or purok')}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].empty_label = _('Choose a category')
        self.fields['photo'].required = False
        self.fields['location_name'].required = False


class ReportVersionFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['report_version'] = forms.CharField(
            widget=forms.HiddenInput(attrs={'id': f'id_{type(self).__name__.lower()}_report_version'}),
            initial=report_version(self.instance) if self.instance.pk else '',
            error_messages={'required': _('Reload this report before submitting the form.')},
        )


class BrgyValidateForm(ReportVersionFormMixin, forms.ModelForm):
    class Meta:
        model   = Report
        fields  = ['validated_by_name', 'brgy_note', 'location_impact', 'brgy_validation_photo']
        widgets = {
            'validated_by_name': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'name'}),
            'brgy_note': forms.Textarea(attrs={'class': 'form-control', 'rows': 3,
                'placeholder': _('e.g. Verified on-site — confirmed accurate location...')}),
        }
        labels  = {
            'validated_by_name': _('Your full name'),
            'brgy_note': _('Verification remark'),
            'location_impact': _('Location Impact'),
            'brgy_validation_photo': _('Validation image'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['validated_by_name'].required = True
        self.fields['brgy_note'].required = True
        self.fields['location_impact'].required = True
        self.fields['location_impact'].choices = [
            ('', _('Select location impact')),
            *Report.LOCATION_IMPACT_CHOICES,
        ]
        self.fields['location_impact'].widget.attrs.update({'class': 'form-control'})
        self.fields['brgy_validation_photo'].required = False
        self.fields['brgy_validation_photo'].widget.attrs.update({
            'class': 'form-control',
            'accept': 'image/*',
        })


class BrgyRejectForm(ReportVersionFormMixin, forms.ModelForm):
    class Meta:
        model   = Report
        fields  = ['rejection_reason']
        widgets = {'rejection_reason': forms.Textarea(attrs={'class': 'form-control', 'rows': 3,
                    'placeholder': _('State the reason for rejection...')})}
        labels  = {'rejection_reason': _('Rejection reason')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['rejection_reason'].required = True


class AdminStatusForm(ReportVersionFormMixin, forms.ModelForm):
    class Meta:
        model   = Report
        fields  = ['status', 'admin_note']
        widgets = {
            'status':     forms.Select(attrs={'class': 'form-control'}),
            'admin_note': forms.Textarea(attrs={'class': 'form-control', 'rows': 3,
                          'placeholder': _('Optional note visible to the citizen...')}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.status
        self.can_update = current in ADMIN_NEXT_STATUS
        labels = dict(Report.STATUS_CHOICES)
        self.fields['status'].choices = [(current, _('Keep current status (%(status)s)') % {'status': labels[current]})]
        if self.can_update:
            following = ADMIN_NEXT_STATUS[current]
            self.fields['status'].choices.append((following, labels[following]))


class AdminResolutionRequestForm(forms.Form):
    mpdo_remarks = forms.CharField(
        required=True,
        label=_('MPDO remarks / reason for requesting resolution'),
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': _('State why formal action or a barangay resolution is needed...'),
        }),
    )


class BarangayResolutionForm(forms.ModelForm):
    resolution_version = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial['resolution_version'] = resolution_version(self.instance)

    class Meta:
        model = BarangayResolution
        fields = ['resolution_title', 'resolution_number', 'resolution_details', 'resolution_document']
        widgets = {
            'resolution_title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Official resolution title')}),
            'resolution_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Resolution number, if available')}),
            'resolution_details': forms.Textarea(attrs={'class': 'form-control', 'rows': 5, 'placeholder': _('Summarize the barangay resolution and requested action...')}),
            'resolution_document': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.doc,.docx,image/*'}),
        }
        labels = {
            'resolution_title': _('Resolution title'),
            'resolution_number': _('Resolution number'),
            'resolution_details': _('Resolution details'),
            'resolution_document': _('Resolution document'),
        }

    def clean(self):
        cleaned = super().clean()
        details = (cleaned.get('resolution_details') or '').strip()
        document = cleaned.get('resolution_document') or getattr(self.instance, 'resolution_document', None)
        if not details and not document:
            self.add_error('resolution_details', _('Provide resolution details or upload a resolution document.'))
        return cleaned


class MayorResolutionReviewForm(forms.ModelForm):
    resolution_version = forms.CharField(widget=forms.HiddenInput)
    project_barangay = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'readonly': 'readonly',
        }),
    )
    estimated_budget = PesoDecimalField(
        required=False,
        max_digits=12,
        decimal_places=2,
        min_value=0,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'inputmode': 'decimal',
            'placeholder': 'e.g. 1,000.00',
        }),
    )

    class Meta:
        model = BarangayResolution
        fields = [
            'mayor_decision', 'mayor_remarks',
            'project_name', 'project_barangay', 'project_location', 'project_description',
            'estimated_budget', 'target_start_date', 'target_completion_date',
            'funding_status_remarks',
        ]
        widgets = {
            'mayor_decision': forms.Select(attrs={'class': 'form-control'}),
            'mayor_remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': _('Decision remarks')}),
            'project_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Approved project name')}),
            'project_location': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Project location or site')}),
            'project_description': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': _('Approved project scope or description')}),
            'target_start_date': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
            'target_completion_date': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
            'funding_status_remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': _('Funding/status remarks')}),
        }
        labels = {
            'mayor_decision': _('Office of the Mayor decision'),
            'mayor_remarks': _('Review remarks'),
            'estimated_budget': _('Estimated budget'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['mayor_decision'].choices = [('', _('Select decision')), *BarangayResolution.DECISION_CHOICES]
        self.fields['mayor_decision'].required = True
        for name in [
            'project_name', 'project_barangay', 'project_location', 'project_description',
            'estimated_budget', 'target_start_date', 'target_completion_date',
            'funding_status_remarks',
        ]:
            self.fields[name].required = False
        if self.instance and self.instance.pk:
            self.initial['resolution_version'] = resolution_version(self.instance)
            barangay = self.instance.project_barangay or self.instance.report.barangay or ''
            self.initial['project_barangay'] = barangay
            self.fields['project_barangay'].initial = barangay

    def clean(self):
        cleaned = super().clean()
        decision = cleaned.get('mayor_decision')
        remarks = (cleaned.get('mayor_remarks') or '').strip()
        if self.instance and self.instance.pk:
            cleaned['project_barangay'] = self.instance.project_barangay or self.instance.report.barangay or ''
        if decision in ('denied', 'returned') and not remarks:
            self.add_error('mayor_remarks', _('Remarks are required for denied or returned resolutions.'))
        if decision == 'approved':
            for field in ('project_name', 'project_barangay', 'project_location', 'project_description'):
                if not cleaned.get(field):
                    self.add_error(field, _('This field is required when approving a resolution.'))
            start = cleaned.get('target_start_date')
            completion = cleaned.get('target_completion_date')
            if start and completion and completion < start:
                self.add_error('target_completion_date', _('Completion date cannot be earlier than the target start date.'))
        return cleaned


class AnnouncementForm(forms.ModelForm):
    concerned_barangay = forms.ChoiceField(
        choices=ANNOUNCEMENT_BARANGAY_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    project_budget = PesoDecimalField(
        required=False,
        max_digits=12,
        decimal_places=2,
        min_value=0,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'inputmode': 'decimal',
            'placeholder': 'e.g. 1,000.00',
        }),
    )
    municipal_status = forms.ChoiceField(
        required=False,
        choices=[('', _('Select project status')), *Announcement.PROJECT_STATUS_CHOICES],
        widget=forms.Select(attrs={'class': 'form-control'}),
    )

    class Meta:
        model   = Announcement
        fields  = [
            'post_type', 'title', 'concerned_barangay', 'location', 'schedule_date',
            'target_beneficiaries', 'requirements', 'contact_person',
            'start_time', 'end_time', 'organizer',
            'project_budget', 'target_completion_date', 'municipal_status',
            'funding_status_remarks',
            'image', 'content', 'is_published',
        ]
        widgets = {
            'post_type': forms.Select(attrs={'class': 'form-control'}),
            'title':     forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Title of the program, event, or project')}),
            'location':  forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Venue, project site, or covered area')}),
            'schedule_date': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
            'target_beneficiaries': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': _('Target beneficiaries or eligible participants')}),
            'requirements': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': _('Requirements, if applicable')}),
            'contact_person': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Contact person or office')}),
            'start_time': forms.TimeInput(format='%H:%M', attrs={'class': 'form-control', 'type': 'time'}),
            'end_time': forms.TimeInput(format='%H:%M', attrs={'class': 'form-control', 'type': 'time'}),
            'organizer': forms.TextInput(attrs={'class': 'form-control', 'placeholder': _('Organizer or responsible office')}),
            'target_completion_date': forms.DateInput(format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'}),
            'funding_status_remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': _('Funding/status remarks')}),
            'image':     forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'content':   forms.Textarea(attrs={'class': 'form-control', 'rows': 5, 'placeholder': _('Write the full details for citizens...')}),
        }
        labels = {
            'post_type': _('Announcement type'),
            'content': _('Description'),
            'schedule_date': _('Date / schedule'),
            'municipal_status': _('Status'),
            'target_beneficiaries': _('Target beneficiaries'),
            'contact_person': _('Contact person or office'),
            'start_time': _('Start time'),
            'end_time': _('End time'),
            'organizer': _('Organizer or responsible office'),
            'project_budget': _('Estimated budget'),
            'funding_status_remarks': _('Funding/status remarks'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['post_type'].choices = [('', _('Select announcement type')), *Announcement.POST_TYPE_CHOICES]
        if not self.is_bound and not self.instance.pk and not self.initial.get('post_type'):
            self.initial['post_type'] = ''
            self.fields['post_type'].initial = ''
        self.fields['image'].required = False
        self.fields['location'].required = False
        self.fields['schedule_date'].required = False
        self.fields['target_beneficiaries'].required = False
        self.fields['requirements'].required = False
        self.fields['contact_person'].required = False
        self.fields['start_time'].required = False
        self.fields['end_time'].required = False
        self.fields['organizer'].required = False
        self.fields['project_budget'].required = False
        self.fields['target_completion_date'].required = False
        self.fields['municipal_status'].required = False
        self.fields['funding_status_remarks'].required = False

    def clean(self):
        cleaned = super().clean()
        post_type = cleaned.get('post_type')

        required_by_type = {
            'program': ['title', 'content', 'concerned_barangay', 'schedule_date', 'location', 'target_beneficiaries', 'contact_person'],
            'event': ['title', 'content', 'concerned_barangay', 'schedule_date', 'start_time', 'end_time', 'location', 'organizer'],
            'project': ['title', 'content', 'concerned_barangay', 'location', 'schedule_date', 'target_completion_date', 'municipal_status'],
        }
        for field in required_by_type.get(post_type, []):
            if not cleaned.get(field):
                self.add_error(field, _('This field is required for this announcement type.'))

        if post_type == 'event':
            start = cleaned.get('start_time')
            end = cleaned.get('end_time')
            if start and end and end <= start:
                self.add_error('end_time', _('End time must be later than start time.'))

        if post_type == 'project':
            start_date = cleaned.get('schedule_date')
            completion = cleaned.get('target_completion_date')
            if start_date and completion and completion < start_date:
                self.add_error('target_completion_date', _('Completion date cannot be earlier than the target start date.'))

        irrelevant_fields = {
            'program': [
                'start_time', 'end_time', 'organizer',
                'project_budget', 'target_completion_date',
                'municipal_status', 'funding_status_remarks',
            ],
            'event': [
                'target_beneficiaries', 'requirements', 'contact_person',
                'project_budget', 'target_completion_date',
                'municipal_status', 'funding_status_remarks',
            ],
            'project': [
                'target_beneficiaries', 'requirements', 'contact_person',
                'start_time', 'end_time', 'organizer',
            ],
        }
        for field in irrelevant_fields.get(post_type, []):
            cleaned[field] = None

        return cleaned
