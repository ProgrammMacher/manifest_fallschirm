BEGIN TRANSACTION;
CREATE TABLE aircraft (
	id INTEGER NOT NULL,
	type VARCHAR(120) NOT NULL,
	registration VARCHAR(50) NOT NULL,
	seats INTEGER NOT NULL,
	max_payload_kg FLOAT,
	default_height INTEGER DEFAULT '3000' NOT NULL,
	active BOOLEAN DEFAULT '1' NOT NULL,
	deleted_at DATETIME,
	deleted_reason VARCHAR(255),
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (registration)
);
CREATE TABLE aircraft_offered_height (
	id INTEGER NOT NULL,
	aircraft_id INTEGER NOT NULL,
	height_m INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_aircraft_offered_height UNIQUE (aircraft_id, height_m),
	FOREIGN KEY(aircraft_id) REFERENCES aircraft (id)
);
CREATE TABLE alembic_version (
	version_num VARCHAR(32) NOT NULL,
	CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
INSERT INTO "alembic_version" VALUES('20261218_invoice_pricing_period');
CREATE TABLE billing_config (
	id INTEGER NOT NULL,
	company_name VARCHAR(200) NOT NULL,
	street VARCHAR(200) NOT NULL,
	zip_code VARCHAR(20) NOT NULL,
	city VARCHAR(200) NOT NULL,
	country VARCHAR(200) DEFAULT 'Deutschland' NOT NULL,
	tax_id VARCHAR(100),
	vat_id VARCHAR(100),
	tax_number VARCHAR(100),
	email VARCHAR(200),
	phone VARCHAR(100),
	mail_sender_address VARCHAR(255),
	mail_sender_name VARCHAR(255),
	mail_subject_template VARCHAR(255) NOT NULL,
	mail_body_template TEXT NOT NULL,
	mail_body_template_manual TEXT NOT NULL,
	payment_reminder_subject_template VARCHAR(255) NOT NULL,
	payment_reminder_body_template TEXT NOT NULL,
	waiver_text_skydiver TEXT,
	waiver_text_tandem TEXT,
	smtp_server VARCHAR(255),
	smtp_fallback_host VARCHAR(255),
	smtp_port INTEGER,
	smtp_use_tls BOOLEAN DEFAULT '1' NOT NULL,
	smtp_use_ssl BOOLEAN DEFAULT '0' NOT NULL,
	smtp_username VARCHAR(255),
	smtp_password VARCHAR(255),
	logo_filename VARCHAR(200),
	payment_methods_text VARCHAR(300),
	bank_name VARCHAR(200),
	iban VARCHAR(50),
	bic VARCHAR(50),
	creditor_id VARCHAR(35) DEFAULT '' NOT NULL,
	pain_version VARCHAR(30) DEFAULT 'pain.008.001.02' NOT NULL,
	payment_terms VARCHAR(200),
	transaction_fee_mode VARCHAR(20) DEFAULT 'none' NOT NULL,
	transaction_fee_fixed_eur NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	transaction_fee_percent NUMERIC(5, 2) DEFAULT '0' NOT NULL,
	website VARCHAR(300),
	instagram_url VARCHAR(300),
	facebook_url VARCHAR(300),
	qr_instagram_filename VARCHAR(200),
	qr_facebook_filename VARCHAR(200),
	qr_website_filename VARCHAR(200),
	canopy_rent_member_eur NUMERIC(10, 2) DEFAULT '15' NOT NULL,
	canopy_rent_member_max_count INTEGER DEFAULT '3' NOT NULL,
	canopy_rent_member_vat_rate NUMERIC(5, 2) DEFAULT '7' NOT NULL,
	canopy_rent_partner_member_eur NUMERIC(10, 2) DEFAULT '15' NOT NULL,
	canopy_rent_partner_member_max_count INTEGER DEFAULT '3' NOT NULL,
	canopy_rent_partner_member_vat_rate NUMERIC(5, 2) DEFAULT '7' NOT NULL,
	canopy_rent_guest_eur NUMERIC(10, 2) DEFAULT '20' NOT NULL,
	canopy_rent_guest_max_count INTEGER DEFAULT '3' NOT NULL,
	canopy_rent_guest_vat_rate NUMERIC(5, 2) DEFAULT '7' NOT NULL,
	canopy_rent_tm_eur NUMERIC(10, 2) DEFAULT '25' NOT NULL,
	canopy_rent_tm_max_count INTEGER DEFAULT '50' NOT NULL,
	canopy_rent_tm_vat_rate NUMERIC(5, 2) DEFAULT '19' NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE billing_orga_config (
	id INTEGER NOT NULL,
	period_id INTEGER NOT NULL,
	orga_fee_eur NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	orga_fee_mode VARCHAR(20) DEFAULT 'period' NOT NULL,
	orga_fee_vat_strategy VARCHAR(20) DEFAULT 'max_status' NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_billing_orga_config UNIQUE (period_id),
	FOREIGN KEY(period_id) REFERENCES billing_price_period (id)
);
CREATE TABLE billing_orga_rule (
	id INTEGER NOT NULL,
	period_id INTEGER NOT NULL,
	status_code VARCHAR(50) NOT NULL,
	apply_orga BOOLEAN DEFAULT '1' NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_billing_orga_rule UNIQUE (period_id, status_code),
	FOREIGN KEY(period_id) REFERENCES billing_price_period (id)
);
CREATE TABLE billing_price (
	id INTEGER NOT NULL,
	period_id INTEGER NOT NULL,
	status_code VARCHAR(50) NOT NULL,
	height_m INTEGER NOT NULL,
	price_eur NUMERIC(10, 2) NOT NULL,
	ku_credit_payout_basis VARCHAR(10) DEFAULT 'gross' NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_price_period_status_height UNIQUE (period_id, status_code, height_m),
	FOREIGN KEY(period_id) REFERENCES billing_price_period (id)
);
CREATE TABLE billing_price_period (
	id INTEGER NOT NULL,
	name VARCHAR(100) NOT NULL,
	valid_from DATE NOT NULL,
	valid_to DATE,
	orga_fee_eur NUMERIC(10, 2),
	orga_fee_mode VARCHAR(20) DEFAULT 'period' NOT NULL,
	orga_fee_vat_strategy VARCHAR(20) DEFAULT 'max_status' NOT NULL,
	is_homebase_default BOOLEAN DEFAULT '0' NOT NULL, membership_fee_normal NUMERIC(10, 2), membership_fee_reduced NUMERIC(10, 2),
	PRIMARY KEY (id)
);
CREATE TABLE course (
	id INTEGER NOT NULL,
	code VARCHAR(20) NOT NULL,
	name VARCHAR(100) NOT NULL,
	jumps INTEGER NOT NULL,
	student_status VARCHAR(50) NOT NULL,
	is_active BOOLEAN NOT NULL,
	sort_order INTEGER NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE course_price (
	id INTEGER NOT NULL,
	period_id INTEGER NOT NULL,
	course_id INTEGER NOT NULL,
	price_eur NUMERIC(10, 2) NOT NULL,
	vat_rate NUMERIC(5, 2) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_course_price_period_course UNIQUE (period_id, course_id),
	FOREIGN KEY(period_id) REFERENCES billing_price_period (id),
	FOREIGN KEY(course_id) REFERENCES course (id)
);
CREATE TABLE email_config (
	id INTEGER NOT NULL,
	company_name VARCHAR(255),
	logo_filename VARCHAR(200),
	street VARCHAR(255),
	zip_code VARCHAR(10),
	city VARCHAR(50),
	website VARCHAR(255),
	email VARCHAR(100),
	tax_number VARCHAR(50),
	instagram_url VARCHAR(255),
	facebook_url VARCHAR(255),
	mail_sender_address VARCHAR(255),
	mail_sender_name VARCHAR(255),
	mail_subject_template VARCHAR(500),
	mail_body_template TEXT,
	smtp_server VARCHAR(255),
	smtp_fallback_host VARCHAR(255),
	smtp_port INTEGER,
	smtp_use_tls BOOLEAN DEFAULT '1' NOT NULL,
	smtp_use_ssl BOOLEAN DEFAULT '0' NOT NULL,
	smtp_username VARCHAR(255),
	smtp_password VARCHAR(255),
	qr_instagram_filename VARCHAR(200),
	qr_facebook_filename VARCHAR(200),
	qr_website_filename VARCHAR(200),
	PRIMARY KEY (id)
);
CREATE TABLE email_send_log (
	id INTEGER NOT NULL,
	sent_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	subject VARCHAR(500),
	body_preview TEXT,
	recipient_count INTEGER,
	recipient_list TEXT,
	mail_type VARCHAR(20),
	status VARCHAR(20),
	error_detail TEXT,
	PRIMARY KEY (id)
);
CREATE TABLE flugplatz (
	id INTEGER NOT NULL,
	name VARCHAR(120) NOT NULL,
	color VARCHAR(20),
	is_home_airfield BOOLEAN,
	active BOOLEAN DEFAULT '1' NOT NULL,
	deleted_at DATETIME,
	deleted_reason VARCHAR(255),
	PRIMARY KEY (id)
);
CREATE TABLE "invoice" (
	billing_address_name VARCHAR(200),
	billing_address_street VARCHAR(200),
	billing_address_zip VARCHAR(20),
	billing_address_city VARCHAR(100),
	billing_address_email VARCHAR(200),
	service_date DATE,
	manual_title VARCHAR(120) DEFAULT 'Manuelle Positionen' NOT NULL,
	id INTEGER NOT NULL,
	seq_number INTEGER,
	person_id INTEGER NOT NULL,
	created_at DATETIME NOT NULL,
	paid_at DATETIME,
	payment_method VARCHAR(20),
	payment_state VARCHAR(20) DEFAULT 'open' NOT NULL,
	prepaid_voucher_amount NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	total_amount NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	is_paid BOOLEAN DEFAULT '0' NOT NULL,
	is_deleted BOOLEAN DEFAULT '0' NOT NULL,
	deleted_at DATETIME,
	deleted_reason VARCHAR(255),
	deleted_by VARCHAR(100),
	stage VARCHAR(10) DEFAULT 'draft' NOT NULL,
	email_last_attempt_at DATETIME,
	email_last_error VARCHAR(500),
	email_last_recipient VARCHAR(255),
	email_last_message_id VARCHAR(255),
	email_sent_at DATETIME,
	email_first_sent_at DATETIME,
	email_sent_ok BOOLEAN DEFAULT '0' NOT NULL,
	email_delivery_confirmed_at DATETIME,
	email_delivery_confirmed_by VARCHAR(100),
	pdf_bytes BLOB,
	is_tandem_kleinunternehmer BOOLEAN DEFAULT '0' NOT NULL,
	is_video_kleinunternehmer BOOLEAN DEFAULT '0' NOT NULL,
	is_aff_teacher_kleinunternehmer BOOLEAN DEFAULT '0' NOT NULL,
	document_type VARCHAR(20) DEFAULT 'invoice' NOT NULL,
	membership_year INTEGER,
	membership_type_snapshot VARCHAR(10),
	membership_months INTEGER,
	invoice_year INTEGER,
	pricing_period_id INTEGER,
	PRIMARY KEY (id),
	CONSTRAINT fk_invoice_pricing_period_id FOREIGN KEY(pricing_period_id) REFERENCES billing_price_period (id),
	FOREIGN KEY(person_id) REFERENCES person (id) ON DELETE RESTRICT
);
CREATE TABLE invoice_item (
	id INTEGER NOT NULL,
	invoice_id INTEGER NOT NULL,
	load_entry_id INTEGER,
	pricing_special_status_id INTEGER,
	pricing_special_status_name_snapshot VARCHAR(100),
	amount NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	item_source VARCHAR(20) DEFAULT 'load' NOT NULL,
	quantity NUMERIC(10, 2) DEFAULT '1' NOT NULL,
	unit_price_gross NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	manual_position_code VARCHAR(50),
	manual_unit VARCHAR(50),
	vat_rate NUMERIC(5, 2) DEFAULT '0' NOT NULL,
	net_amount NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	vat_amount NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	description VARCHAR(200),
	price_source_eur NUMERIC(10, 2),
	price_source_vat_rate NUMERIC(5, 2),
	ku_credit_payout_basis VARCHAR(10),
	ku_credit_payout_amount NUMERIC(10, 2),
	PRIMARY KEY (id),
	FOREIGN KEY(invoice_id) REFERENCES invoice (id) ON DELETE CASCADE,
	FOREIGN KEY(load_entry_id) REFERENCES load_entry (id) ON DELETE RESTRICT,
	FOREIGN KEY(pricing_special_status_id) REFERENCES pricing_special_status (id) ON DELETE RESTRICT
);
CREATE TABLE invoice_payment_reminder (
	id INTEGER NOT NULL,
	invoice_id INTEGER NOT NULL,
	sent_at DATETIME NOT NULL,
	recipient VARCHAR(255) NOT NULL,
	cc_recipients TEXT,
	subject VARCHAR(255) NOT NULL,
	message_id VARCHAR(255),
	sent_by VARCHAR(100),
	PRIMARY KEY (id),
	FOREIGN KEY(invoice_id) REFERENCES invoice (id) ON DELETE CASCADE
);
CREATE TABLE load (
	id INTEGER NOT NULL,
	load_number INTEGER NOT NULL,
	height_m INTEGER NOT NULL,
	max_payload_kg FLOAT,
	status VARCHAR(30) DEFAULT 'open' NOT NULL,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	scheduled_time DATETIME,
	actual_time DATETIME,
	fuel_required BOOLEAN DEFAULT '0' NOT NULL,
	airfield_id INTEGER NOT NULL,
	aircraft_id INTEGER NOT NULL,
	pricing_model_id INTEGER,
	PRIMARY KEY (id),
	FOREIGN KEY(airfield_id) REFERENCES flugplatz (id),
	FOREIGN KEY(aircraft_id) REFERENCES aircraft (id),
	FOREIGN KEY(pricing_model_id) REFERENCES billing_price_period (id)
);
CREATE TABLE load_entry (
	id INTEGER NOT NULL,
	load_id INTEGER NOT NULL,
	person_id INTEGER NOT NULL,
	status_definition_id INTEGER,
	pricing_special_status_id INTEGER,
	pricing_special_status_name_snapshot VARCHAR(100),
	pricing_special_status_price_snapshot_eur NUMERIC(10, 2),
	seat INTEGER,
	height_m INTEGER DEFAULT '0' NOT NULL,
	status_code VARCHAR(50) NOT NULL,
	is_teacher BOOLEAN DEFAULT '0' NOT NULL,
	is_video BOOLEAN DEFAULT '0' NOT NULL,
	gear_rental BOOLEAN DEFAULT '0' NOT NULL,
	payload_kg FLOAT,
	billed BOOLEAN DEFAULT '0' NOT NULL,
	billed_at DATETIME,
	paid BOOLEAN DEFAULT '0' NOT NULL,
	paid_at DATETIME,
	final_price FLOAT,
	preis_berechnet FLOAT,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, is_aff_repeat BOOLEAN DEFAULT '0' NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(load_id) REFERENCES load (id),
	FOREIGN KEY(person_id) REFERENCES person (id),
	FOREIGN KEY(status_definition_id) REFERENCES status_definitions (id),
	FOREIGN KEY(pricing_special_status_id) REFERENCES pricing_special_status (id) ON DELETE RESTRICT
);
CREATE TABLE mobile_person_intake_draft (
	id INTEGER NOT NULL,
	mode VARCHAR(20) NOT NULL,
	status VARCHAR(20) DEFAULT 'open' NOT NULL,
	submission_token_hash VARCHAR(64) NOT NULL,
	submission_idempotency_key_hash VARCHAR(64),
	expires_at DATETIME NOT NULL,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	submitted_at DATETIME,
	reviewed_at DATETIME,
	reviewed_by VARCHAR(100),
	person_id INTEGER,
	rejection_reason TEXT,
	first_name VARCHAR(50),
	last_name VARCHAR(50),
	birthdate DATE,
	weight_kg INTEGER,
	height_cm INTEGER,
	phone VARCHAR(30),
	email VARCHAR(100),
	street_and_number VARCHAR(120),
	zip_code VARCHAR(10),
	city VARCHAR(50),
	emergency_name VARCHAR(100),
	emergency_relation VARCHAR(50),
	emergency_phone VARCHAR(30),
	license_number VARCHAR(50),
	license_type VARCHAR(50),
	license_valid_until DATE,
	insurance_provider VARCHAR(100),
	insurance_number VARCHAR(100),
	is_member BOOLEAN,
	is_partner_verein BOOLEAN,
	PRIMARY KEY (id),
	CONSTRAINT ck_mobile_person_intake_draft_mode CHECK (mode IN ('tandem_guest', 'jumper')),
	CONSTRAINT ck_mobile_person_intake_draft_status CHECK (status IN ('open', 'submitted', 'accepted', 'discarded', 'expired')),
	UNIQUE (submission_token_hash),
	UNIQUE (submission_idempotency_key_hash),
	FOREIGN KEY(person_id) REFERENCES person (id) ON DELETE RESTRICT
);
CREATE TABLE person (
	id INTEGER NOT NULL,
	first_name VARCHAR(50) NOT NULL,
	last_name VARCHAR(50) NOT NULL,
	phone VARCHAR(30) NOT NULL,
	email VARCHAR(100),
	weight_kg INTEGER NOT NULL,
	height_cm INTEGER,
	birthdate DATE,
	street_and_number VARCHAR(120),
	zip_code VARCHAR(10),
	city VARCHAR(50),
	is_member BOOLEAN DEFAULT '0' NOT NULL,
	is_partner_verein BOOLEAN DEFAULT '0' NOT NULL,
	is_tandem_guest BOOLEAN DEFAULT '0' NOT NULL,
	is_tandemmaster BOOLEAN DEFAULT '0' NOT NULL,
	is_tandem_kleinunternehmer BOOLEAN DEFAULT '0' NOT NULL,
	is_student BOOLEAN DEFAULT '0' NOT NULL,
	is_video BOOLEAN DEFAULT '0' NOT NULL,
	is_video_kleinunternehmer BOOLEAN DEFAULT '0' NOT NULL,
	is_aff_teacher_kleinunternehmer BOOLEAN DEFAULT '0' NOT NULL,
	is_teacher BOOLEAN DEFAULT '0' NOT NULL,
	teacher_license_expires DATE,
	is_aff_teacher BOOLEAN DEFAULT '0' NOT NULL,
	is_aff_student BOOLEAN DEFAULT '0' NOT NULL,
	license_number VARCHAR(50),
	insurance_provider VARCHAR(100),
	insurance_number VARCHAR(100),
	license_file VARCHAR(255),
	insurance_file VARCHAR(255),
	emergency_name VARCHAR(100),
	emergency_relation VARCHAR(50),
	emergency_phone VARCHAR(30),
	emergency_email VARCHAR(100),
	iban VARCHAR(34),
	bic VARCHAR(11),
	account_holder VARCHAR(120),
	sepa_enabled BOOLEAN DEFAULT '0' NOT NULL,
	sepa_mandate_reference VARCHAR(32),
	sepa_mandate_date DATE,
	sepa_first_collection_done BOOLEAN DEFAULT '0' NOT NULL,
	comment TEXT,
	notes TEXT,
	original_name VARCHAR(120),
	newsletter_opt_out BOOLEAN DEFAULT '0' NOT NULL,
	newsletter_unsubscribe_token VARCHAR(64),
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	liability_waiver_date DATE,
	deleted_at DATETIME,
	deleted_reason VARCHAR(255), membership_type VARCHAR(10), membership_since DATE,
	PRIMARY KEY (id)
);
CREATE TABLE price_audit_log (
	id INTEGER NOT NULL,
	timestamp DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	user VARCHAR(100) NOT NULL,
	action VARCHAR(255) NOT NULL,
	old_value TEXT,
	new_value TEXT,
	reason VARCHAR(255) NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE pricing_special_status (
	id INTEGER NOT NULL,
	name VARCHAR(100) NOT NULL,
	description VARCHAR(255),
	is_active BOOLEAN DEFAULT '1' NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (name)
);
CREATE TABLE pricing_special_status_price (
	id INTEGER NOT NULL,
	period_id INTEGER NOT NULL,
	special_status_id INTEGER NOT NULL,
	height_m INTEGER NOT NULL,
	price_eur NUMERIC(10, 2) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_special_status_price_period_height UNIQUE (period_id, special_status_id, height_m),
	FOREIGN KEY(period_id) REFERENCES billing_price_period (id) ON DELETE RESTRICT,
	FOREIGN KEY(special_status_id) REFERENCES pricing_special_status (id) ON DELETE RESTRICT
);
CREATE TABLE sepa_config (
	id INTEGER NOT NULL,
	creditor_id VARCHAR(35) DEFAULT '' NOT NULL,
	creditor_name VARCHAR(140) DEFAULT '' NOT NULL,
	creditor_iban VARCHAR(34) DEFAULT '' NOT NULL,
	creditor_bic VARCHAR(11) DEFAULT '' NOT NULL,
	creditor_country VARCHAR(2) DEFAULT 'DE' NOT NULL,
	pain_version VARCHAR(30) DEFAULT 'pain.008.001.02' NOT NULL,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	PRIMARY KEY (id)
);
CREATE TABLE sepa_export (
	id INTEGER NOT NULL,
	export_code VARCHAR(20) NOT NULL,
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	created_by VARCHAR(100) NOT NULL,
	invoice_count INTEGER DEFAULT '0' NOT NULL,
	total_amount NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	file_name VARCHAR(255) NOT NULL,
	file_path VARCHAR(1024) NOT NULL,
	status VARCHAR(30) DEFAULT 'created' NOT NULL,
	xml_version VARCHAR(30) DEFAULT 'pain.008.001.02' NOT NULL,
	selection_scope VARCHAR(30) DEFAULT 'manual' NOT NULL,
	message_id VARCHAR(100),
	payment_information_id VARCHAR(100),
	collection_date DATE,
	control_sum NUMERIC(10, 2),
	transaction_count INTEGER,
	submitted_at DATETIME,
	submitted_by VARCHAR(100),
	executed_at DATETIME,
	executed_by VARCHAR(100),
	file_deleted_at DATETIME,
	file_deleted_by VARCHAR(100),
	PRIMARY KEY (id)
);
CREATE TABLE sepa_export_invoice (
	id INTEGER NOT NULL,
	export_id INTEGER NOT NULL,
	invoice_id INTEGER NOT NULL,
	invoice_number_snapshot VARCHAR(50) NOT NULL,
	invoice_total_snapshot NUMERIC(10, 2) DEFAULT '0' NOT NULL,
	person_name_snapshot VARCHAR(200) NOT NULL,
	iban_snapshot VARCHAR(34),
	mandate_reference_snapshot VARCHAR(32),
	payment_method_snapshot VARCHAR(20),
	payment_state_snapshot VARCHAR(20) NOT NULL,
	end_to_end_id_snapshot VARCHAR(100),
	sequence_type_snapshot VARCHAR(10),
	remittance_information_snapshot VARCHAR(500),
	load_date_from DATE,
	load_date_to DATE,
	load_dates_text VARCHAR(500),
	PRIMARY KEY (id),
	FOREIGN KEY(export_id) REFERENCES sepa_export (id) ON DELETE CASCADE,
	FOREIGN KEY(invoice_id) REFERENCES invoice (id) ON DELETE RESTRICT
);
CREATE TABLE status_definitions (
	id INTEGER NOT NULL,
	code VARCHAR(50) NOT NULL,
	label VARCHAR(100) NOT NULL,
	beschreibung VARCHAR(255),
	sort_order INTEGER DEFAULT '100' NOT NULL,
	preis_1500 NUMERIC(10, 2),
	preis_3000 NUMERIC(10, 2),
	preis_4000 NUMERIC(10, 2),
	vat_rate NUMERIC(5, 2) DEFAULT '0' NOT NULL,
	valid_from DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
	valid_to DATETIME,
	is_active BOOLEAN DEFAULT '1' NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_valid_range CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE INDEX ix_person_last_name ON person (last_name);
CREATE INDEX ix_person_email ON person (email);
CREATE INDEX ix_person_deleted_at ON person (deleted_at);
CREATE INDEX ix_person_first_name ON person (first_name);
CREATE INDEX ix_person_phone ON person (phone);
CREATE INDEX ix_person_newsletter_unsubscribe_token ON person (newsletter_unsubscribe_token);
CREATE INDEX ix_person_iban ON person (iban);
CREATE INDEX ix_person_sepa_mandate_reference ON person (sepa_mandate_reference);
CREATE INDEX ix_status_definitions_code ON status_definitions (code);
CREATE INDEX ix_status_definitions_is_active ON status_definitions (is_active);
CREATE INDEX ix_status_definitions_sort_order ON status_definitions (sort_order);
CREATE INDEX ix_status_definitions_label ON status_definitions (label);
CREATE INDEX ix_pricing_special_status_is_active ON pricing_special_status (is_active);
CREATE INDEX ix_sepa_export_created_at ON sepa_export (created_at);
CREATE INDEX ix_sepa_export_status ON sepa_export (status);
CREATE UNIQUE INDEX ix_sepa_export_export_code ON sepa_export (export_code);
CREATE INDEX ix_billing_price_period_id ON billing_price (period_id);
CREATE INDEX ix_billing_price_status_code ON billing_price (status_code);
CREATE INDEX ix_billing_orga_rule_period_id ON billing_orga_rule (period_id);
CREATE INDEX ix_billing_orga_rule_status_code ON billing_orga_rule (status_code);
CREATE INDEX ix_billing_orga_config_period_id ON billing_orga_config (period_id);
CREATE INDEX ix_load_airfield_id ON load (airfield_id);
CREATE INDEX ix_load_fuel_required ON load (fuel_required);
CREATE INDEX ix_load_load_number ON load (load_number);
CREATE INDEX ix_load_pricing_model_id ON load (pricing_model_id);
CREATE INDEX ix_load_aircraft_id ON load (aircraft_id);
CREATE INDEX ix_pricing_special_status_price_period_id ON pricing_special_status_price (period_id);
CREATE INDEX ix_pricing_special_status_price_special_status_id ON pricing_special_status_price (special_status_id);
CREATE INDEX ix_mobile_person_intake_draft_expires_at ON mobile_person_intake_draft (expires_at);
CREATE INDEX ix_mobile_person_intake_draft_created_at ON mobile_person_intake_draft (created_at);
CREATE INDEX ix_mobile_person_intake_draft_mode ON mobile_person_intake_draft (mode);
CREATE INDEX ix_mobile_person_intake_draft_status ON mobile_person_intake_draft (status);
CREATE INDEX ix_mobile_person_intake_draft_submitted_at ON mobile_person_intake_draft (submitted_at);
CREATE INDEX ix_mobile_person_intake_draft_person_id ON mobile_person_intake_draft (person_id);
CREATE INDEX ix_load_entry_pricing_special_status_id ON load_entry (pricing_special_status_id);
CREATE INDEX ix_load_entry_person_id ON load_entry (person_id);
CREATE INDEX ix_load_entry_billed ON load_entry (billed);
CREATE INDEX ix_load_entry_status_code ON load_entry (status_code);
CREATE INDEX ix_load_entry_load_id ON load_entry (load_id);
CREATE INDEX ix_load_entry_status_definition_id ON load_entry (status_definition_id);
CREATE INDEX ix_load_entry_paid ON load_entry (paid);
CREATE INDEX ix_invoice_payment_reminder_sent_at ON invoice_payment_reminder (sent_at);
CREATE INDEX ix_invoice_payment_reminder_invoice_id ON invoice_payment_reminder (invoice_id);
CREATE INDEX ix_sepa_export_invoice_invoice_id ON sepa_export_invoice (invoice_id);
CREATE INDEX ix_sepa_export_invoice_export_id ON sepa_export_invoice (export_id);
CREATE INDEX ix_invoice_item_item_source ON invoice_item (item_source);
CREATE INDEX ix_invoice_item_invoice_id ON invoice_item (invoice_id);
CREATE INDEX ix_invoice_item_load_entry_id ON invoice_item (load_entry_id);
CREATE INDEX ix_invoice_item_pricing_special_status_id ON invoice_item (pricing_special_status_id);
CREATE INDEX ix_aircraft_offered_height_aircraft_id ON aircraft_offered_height (aircraft_id);
CREATE UNIQUE INDEX ix_course_code ON course (code);
CREATE INDEX ix_course_price_period_id ON course_price (period_id);
CREATE INDEX ix_course_price_course_id ON course_price (course_id);
CREATE INDEX ix_invoice_is_video_kleinunternehmer ON invoice (is_video_kleinunternehmer);
CREATE INDEX ix_invoice_seq_number ON invoice (seq_number);
CREATE INDEX ix_invoice_is_tandem_kleinunternehmer ON invoice (is_tandem_kleinunternehmer);
CREATE INDEX ix_invoice_stage ON invoice (stage);
CREATE INDEX ix_invoice_is_deleted ON invoice (is_deleted);
CREATE INDEX ix_invoice_payment_state ON invoice (payment_state);
CREATE INDEX ix_invoice_is_aff_teacher_kleinunternehmer ON invoice (is_aff_teacher_kleinunternehmer);
CREATE INDEX ix_invoice_person_id ON invoice (person_id);
CREATE UNIQUE INDEX ux_invoice_year_seq ON invoice (invoice_year, seq_number);
CREATE INDEX ix_invoice_is_paid ON invoice (is_paid);
CREATE INDEX ix_invoice_pricing_period_id ON invoice (pricing_period_id);
COMMIT;
