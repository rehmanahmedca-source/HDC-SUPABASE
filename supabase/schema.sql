-- HDC ERP Supabase schema — generated from hdc/models.
-- Review and run in the Supabase SQL editor. No credentials are stored here.
-- Safe for a new database; existing databases should be backed up first.

BEGIN;

-- hdc_account
CREATE TABLE IF NOT EXISTS hdc_account (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	type VARCHAR(20) NOT NULL, 
	opening_balance FLOAT, 
	opening_balance_minor BIGINT, 
	bank_name VARCHAR(120), 
	account_number VARCHAR(80), 
	iban VARCHAR(80), 
	auto_generated BOOLEAN, 
	auto_source VARCHAR(40), 
	status VARCHAR(20), 
	is_void BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	class_category VARCHAR(50), 
	class_subcategory VARCHAR(80), 
	class_account_type VARCHAR(100), 
	channel VARCHAR(30), 
	cash_location VARCHAR(120), 
	cash_responsible VARCHAR(120), 
	wallet_provider VARCHAR(100), 
	wallet_number VARCHAR(80), 
	wallet_holder VARCHAR(120), 
	linked_entity_type VARCHAR(30), 
	linked_party_name VARCHAR(160), 
	note VARCHAR(500), 
	updated_by VARCHAR(80), 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_account_intent_rule
CREATE TABLE IF NOT EXISTS hdc_account_intent_rule (
	id BIGSERIAL NOT NULL, 
	tx_type VARCHAR(60) NOT NULL, 
	label VARCHAR(120), 
	direction VARCHAR(12), 
	show_from_account BOOLEAN, 
	show_to_account BOOLEAN, 
	to_account_required BOOLEAN, 
	show_project BOOLEAN, 
	project_required BOOLEAN, 
	show_stage BOOLEAN, 
	stage_required BOOLEAN, 
	show_related BOOLEAN, 
	related_type VARCHAR(30), 
	show_party BOOLEAN, 
	party_required BOOLEAN, 
	show_reference BOOLEAN, 
	show_expense_category BOOLEAN, 
	show_office_target BOOLEAN, 
	is_active BOOLEAN, 
	sort_order INTEGER, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_account_reconciliation
CREATE TABLE IF NOT EXISTS hdc_account_reconciliation (
	id BIGSERIAL NOT NULL, 
	account_id BIGINT NOT NULL, 
	previous_reconciliation_id BIGINT, 
	adjustment_transaction_id BIGINT, 
	reconciliation_date DATE NOT NULL, 
	period_start_at TIMESTAMP WITHOUT TIME ZONE, 
	period_end_at TIMESTAMP WITHOUT TIME ZONE, 
	previous_balance FLOAT, 
	opening_balance FLOAT, 
	transaction_in FLOAT, 
	transaction_out FLOAT, 
	transaction_net FLOAT, 
	expected_balance FLOAT, 
	actual_balance FLOAT, 
	difference FLOAT, 
	final_reconciled_balance FLOAT, 
	previous_balance_minor BIGINT, 
	opening_balance_minor BIGINT, 
	transaction_in_minor BIGINT, 
	transaction_out_minor BIGINT, 
	transaction_net_minor BIGINT, 
	expected_balance_minor BIGINT, 
	actual_balance_minor BIGINT, 
	difference_minor BIGINT, 
	final_reconciled_balance_minor BIGINT, 
	difference_type VARCHAR(20), 
	status VARCHAR(20), 
	note VARCHAR(500), 
	created_by VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_account_txn
CREATE TABLE IF NOT EXISTS hdc_account_txn (
	id BIGSERIAL NOT NULL, 
	date DATE, 
	amount FLOAT, 
	amount_minor BIGINT, 
	type VARCHAR(40), 
	from_account_id BIGINT NOT NULL, 
	to_account_id BIGINT, 
	executed_by_account_id BIGINT NOT NULL, 
	project_id BIGINT, 
	stage_id BIGINT, 
	related_entity_type VARCHAR(40), 
	related_entity_id BIGINT, 
	party_name VARCHAR(120), 
	category VARCHAR(20) NOT NULL, 
	note VARCHAR(400), 
	reference_id VARCHAR(120), 
	group_id VARCHAR(64), 
	source_type VARCHAR(80), 
	source_id BIGINT, 
	is_void BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	reversal_of_txn_id BIGINT, 
	reversed_by_txn_id BIGINT, 
	reconciliation_id BIGINT, 
	void_reason VARCHAR(300), 
	voided_by VARCHAR(80), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	reason VARCHAR(300), 
	idempotency_key VARCHAR(64), 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_activity_log
CREATE TABLE IF NOT EXISTS hdc_activity_log (
	id BIGSERIAL NOT NULL, 
	user_id BIGINT, 
	username VARCHAR(80), 
	action_type VARCHAR(40) NOT NULL, 
	description TEXT NOT NULL, 
	entity_type VARCHAR(80) NOT NULL, 
	entity_id VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_alert
CREATE TABLE IF NOT EXISTS hdc_alert (
	id BIGSERIAL NOT NULL, 
	key VARCHAR(120), 
	level VARCHAR(20), 
	message TEXT NOT NULL, 
	project_id BIGINT, 
	stage_id BIGINT, 
	resolved BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_allowance_category
CREATE TABLE IF NOT EXISTS hdc_allowance_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	description VARCHAR(250), 
	is_active BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- hdc_attendance
CREATE TABLE IF NOT EXISTS hdc_attendance (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT NOT NULL, 
	worker_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	date DATE NOT NULL, 
	hours_worked FLOAT, 
	overtime_hours FLOAT, 
	full_day_equivalent FLOAT, 
	total_wage FLOAT, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_attendance UNIQUE (project_id, worker_id, date)
);

-- hdc_attendance_day
CREATE TABLE IF NOT EXISTS hdc_attendance_day (
	id BIGSERIAL NOT NULL, 
	worker_id BIGINT NOT NULL, 
	date DATE NOT NULL, 
	total_hours FLOAT, 
	day_value FLOAT, 
	overtime_hours FLOAT, 
	entry_count INTEGER, 
	is_void BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_attendance_day_worker_date UNIQUE (worker_id, date)
);

-- hdc_attendance_mark
CREATE TABLE IF NOT EXISTS hdc_attendance_mark (
	id BIGSERIAL NOT NULL, 
	worker_id BIGINT NOT NULL, 
	date DATE NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	notes VARCHAR(250), 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_attendance_mark_worker_date UNIQUE (worker_id, date)
);

-- hdc_cash_day_lock
CREATE TABLE IF NOT EXISTS hdc_cash_day_lock (
	id BIGSERIAL NOT NULL, 
	lock_date DATE NOT NULL, 
	total_expected FLOAT, 
	total_counted FLOAT, 
	difference FLOAT, 
	note VARCHAR(500), 
	locked_by VARCHAR(80), 
	locked_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_cash_day_position
CREATE TABLE IF NOT EXISTS hdc_cash_day_position (
	id BIGSERIAL NOT NULL, 
	position_date DATE NOT NULL, 
	account_id BIGINT NOT NULL, 
	account_name VARCHAR(120), 
	opening FLOAT, 
	opening_minor BIGINT, 
	amount_in FLOAT, 
	amount_in_minor BIGINT, 
	amount_out FLOAT, 
	amount_out_minor BIGINT, 
	transfer_in FLOAT, 
	transfer_in_minor BIGINT, 
	transfer_out FLOAT, 
	transfer_out_minor BIGINT, 
	expected_closing FLOAT, 
	expected_closing_minor BIGINT, 
	counted FLOAT, 
	counted_minor BIGINT, 
	difference FLOAT, 
	difference_minor BIGINT, 
	is_locked BOOLEAN, 
	locked_by VARCHAR(80), 
	locked_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_by VARCHAR(80), 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_hdc_cash_day_position UNIQUE (position_date, account_id)
);

-- hdc_cash_flow_category
CREATE TABLE IF NOT EXISTS hdc_cash_flow_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	direction VARCHAR(10), 
	is_active BOOLEAN, 
	sort_order INTEGER, 
	notes VARCHAR(300), 
	party_mode VARCHAR(10), 
	project_mode VARCHAR(10), 
	party_types VARCHAR(200), 
	loan_effect VARCHAR(12), 
	project_effect VARCHAR(12), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_cash_flow_entry
CREATE TABLE IF NOT EXISTS hdc_cash_flow_entry (
	id BIGSERIAL NOT NULL, 
	direction VARCHAR(10) NOT NULL, 
	amount FLOAT, 
	amount_minor BIGINT, 
	account_id BIGINT, 
	destination_account_id BIGINT, 
	category_id BIGINT, 
	subcategory_id BIGINT, 
	party_id BIGINT, 
	party_name VARCHAR(160), 
	party_type VARCHAR(40), 
	description VARCHAR(200), 
	note VARCHAR(500), 
	reference VARCHAR(80), 
	attachment_uri VARCHAR(300), 
	attachment_name VARCHAR(200), 
	date_posted TIMESTAMP WITHOUT TIME ZONE, 
	project_id BIGINT, 
	stage_id BIGINT, 
	created_by VARCHAR(80), 
	updated_by VARCHAR(80), 
	source_type VARCHAR(50), 
	source_id BIGINT, 
	account_tx_id BIGINT, 
	is_void BOOLEAN, 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	voided_by VARCHAR(80), 
	void_reason VARCHAR(300), 
	amends_entry_id BIGINT, 
	superseded_by_entry_id BIGINT, 
	reconciliation_id BIGINT, 
	idempotency_key VARCHAR(64), 
	revision INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_cash_flow_entry_audit
CREATE TABLE IF NOT EXISTS hdc_cash_flow_entry_audit (
	id BIGSERIAL NOT NULL, 
	entry_id BIGINT NOT NULL, 
	action VARCHAR(20) NOT NULL, 
	before_json TEXT, 
	after_json TEXT, 
	reason VARCHAR(300), 
	changed_by VARCHAR(80), 
	changed_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_cash_flow_entry_item
CREATE TABLE IF NOT EXISTS hdc_cash_flow_entry_item (
	id BIGSERIAL NOT NULL, 
	entry_id BIGINT NOT NULL, 
	subcategory_id BIGINT NOT NULL, 
	item_name VARCHAR(120) NOT NULL, 
	quantity NUMERIC(18, 3), 
	unit VARCHAR(30), 
	unit_price_minor BIGINT, 
	line_total_minor BIGINT, 
	specification VARCHAR(120), 
	sort_order INTEGER NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_cash_flow_party
CREATE TABLE IF NOT EXISTS hdc_cash_flow_party (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	party_type VARCHAR(40), 
	category_id BIGINT, 
	category_auto BOOLEAN, 
	phone VARCHAR(40), 
	note VARCHAR(300), 
	is_active BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_cash_flow_subcategory
CREATE TABLE IF NOT EXISTS hdc_cash_flow_subcategory (
	id BIGSERIAL NOT NULL, 
	category_id BIGINT NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	is_active BOOLEAN, 
	notes VARCHAR(300), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_custom_formula
CREATE TABLE IF NOT EXISTS hdc_custom_formula (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	category VARCHAR(50), 
	expression VARCHAR(500) NOT NULL, 
	variables VARCHAR(500), 
	description VARCHAR(200), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_delivery
CREATE TABLE IF NOT EXISTS hdc_delivery (
	id BIGSERIAL NOT NULL, 
	purchase_id BIGINT NOT NULL, 
	material_id BIGINT NOT NULL, 
	project_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	quantity FLOAT, 
	date DATE, 
	notes VARCHAR(300), 
	delivery_person VARCHAR(120), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_estimation
CREATE TABLE IF NOT EXISTS hdc_estimation (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	total_cost FLOAT, 
	status VARCHAR(20), 
	project_id BIGINT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_estimation_stage
CREATE TABLE IF NOT EXISTS hdc_estimation_stage (
	id BIGSERIAL NOT NULL, 
	estimation_id BIGINT NOT NULL, 
	stage_name VARCHAR(120) NOT NULL, 
	calc_type VARCHAR(20), 
	rate FLOAT, 
	quantity FLOAT, 
	total FLOAT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_expense
CREATE TABLE IF NOT EXISTS hdc_expense (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	tip_worker_id BIGINT, 
	category_id BIGINT, 
	amount FLOAT, 
	date DATE, 
	remarks VARCHAR(200), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_expense_category
CREATE TABLE IF NOT EXISTS hdc_expense_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- hdc_labour_ledger
CREATE TABLE IF NOT EXISTS hdc_labour_ledger (
	id BIGSERIAL NOT NULL, 
	worker_id BIGINT NOT NULL, 
	date DATE, 
	entry_type VARCHAR(20) NOT NULL, 
	amount FLOAT, 
	project_id BIGINT, 
	stage_id BIGINT, 
	time_entry_id BIGINT, 
	notes TEXT, 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_labour_rate_history
CREATE TABLE IF NOT EXISTS hdc_labour_rate_history (
	id BIGSERIAL NOT NULL, 
	worker_id BIGINT NOT NULL, 
	old_rate FLOAT, 
	new_rate FLOAT, 
	effective_from DATE, 
	reason TEXT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_loan
CREATE TABLE IF NOT EXISTS hdc_loan (
	id BIGSERIAL NOT NULL, 
	loan_code VARCHAR(30), 
	direction VARCHAR(10) NOT NULL, 
	party_id BIGINT, 
	party_name VARCHAR(160) NOT NULL, 
	party_type VARCHAR(40), 
	phone VARCHAR(40), 
	party_account_id BIGINT, 
	principal FLOAT, 
	principal_minor BIGINT, 
	interest_rate FLOAT, 
	purpose VARCHAR(200), 
	start_date DATE, 
	due_date DATE, 
	account_id BIGINT, 
	status VARCHAR(10), 
	closed_at TIMESTAMP WITHOUT TIME ZONE, 
	closed_by VARCHAR(80), 
	close_reason VARCHAR(300), 
	note VARCHAR(500), 
	created_by VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_loan_movement
CREATE TABLE IF NOT EXISTS hdc_loan_movement (
	id BIGSERIAL NOT NULL, 
	loan_id BIGINT NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	date DATE, 
	account_id BIGINT, 
	amount FLOAT, 
	amount_minor BIGINT, 
	principal_amount FLOAT, 
	principal_amount_minor BIGINT, 
	interest_amount FLOAT, 
	interest_amount_minor BIGINT, 
	cash_flow_entry_id BIGINT, 
	account_txn_id BIGINT, 
	source_type VARCHAR(40), 
	reference VARCHAR(80), 
	note VARCHAR(500), 
	is_void BOOLEAN, 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	voided_by VARCHAR(80), 
	void_reason VARCHAR(300), 
	created_by VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_material
CREATE TABLE IF NOT EXISTS hdc_material (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	unit VARCHAR(30) NOT NULL, 
	is_active BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_material_category
CREATE TABLE IF NOT EXISTS hdc_material_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	status VARCHAR(20), 
	is_void BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_material_classification
CREATE TABLE IF NOT EXISTS hdc_material_classification (
	id BIGSERIAL NOT NULL, 
	material_kind VARCHAR(10) NOT NULL, 
	material_id BIGINT NOT NULL, 
	category_id BIGINT, 
	subcategory_id BIGINT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_material_classification_item UNIQUE (material_kind, material_id)
);

-- hdc_material_subcategory
CREATE TABLE IF NOT EXISTS hdc_material_subcategory (
	id BIGSERIAL NOT NULL, 
	category_id BIGINT NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_material_subcategory_name UNIQUE (category_id, name)
);

-- hdc_material_usage
CREATE TABLE IF NOT EXISTS hdc_material_usage (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	material_id BIGINT NOT NULL, 
	qty FLOAT, 
	rate FLOAT, 
	total FLOAT, 
	used_at DATE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_material_v2
CREATE TABLE IF NOT EXISTS hdc_material_v2 (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	unit VARCHAR(20), 
	category_id BIGINT, 
	status VARCHAR(20), 
	is_void BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_office_expense
CREATE TABLE IF NOT EXISTS hdc_office_expense (
	id BIGSERIAL NOT NULL, 
	office_staff_id BIGINT, 
	office_staff_ledger_id BIGINT, 
	date DATE, 
	category VARCHAR(80), 
	amount FLOAT, 
	remarks VARCHAR(250), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_office_expense_category
CREATE TABLE IF NOT EXISTS hdc_office_expense_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- hdc_office_staff
CREATE TABLE IF NOT EXISTS hdc_office_staff (
	id BIGSERIAL NOT NULL, 
	staff_code VARCHAR(20) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	role_type VARCHAR(80), 
	phone VARCHAR(30), 
	monthly_salary FLOAT, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (staff_code)
);

-- hdc_office_staff_attendance
CREATE TABLE IF NOT EXISTS hdc_office_staff_attendance (
	id BIGSERIAL NOT NULL, 
	staff_id BIGINT NOT NULL, 
	date DATE NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	notes VARCHAR(250), 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_office_staff_attendance_staff_date UNIQUE (staff_id, date)
);

-- hdc_office_staff_ledger
CREATE TABLE IF NOT EXISTS hdc_office_staff_ledger (
	id BIGSERIAL NOT NULL, 
	staff_id BIGINT NOT NULL, 
	date DATE, 
	entry_type VARCHAR(20) NOT NULL, 
	amount FLOAT, 
	notes TEXT, 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_owner_payment
CREATE TABLE IF NOT EXISTS hdc_owner_payment (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT NOT NULL, 
	received_to_account_id BIGINT, 
	source_entry_id BIGINT, 
	amount FLOAT, 
	date DATE, 
	remarks VARCHAR(200), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_party_category
CREATE TABLE IF NOT EXISTS hdc_party_category (
	id BIGSERIAL NOT NULL, 
	key VARCHAR(60) NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	description VARCHAR(300), 
	icon VARCHAR(60), 
	colour VARCHAR(30), 
	sort_order INTEGER, 
	is_active BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_payroll_item
CREATE TABLE IF NOT EXISTS hdc_payroll_item (
	id BIGSERIAL NOT NULL, 
	run_id BIGINT NOT NULL, 
	worker_id BIGINT NOT NULL, 
	total_hours FLOAT, 
	total_overtime FLOAT, 
	gross_amount FLOAT, 
	advance_deducted FLOAT, 
	net_pay FLOAT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_payroll_run
CREATE TABLE IF NOT EXISTS hdc_payroll_run (
	id BIGSERIAL NOT NULL, 
	date_from DATE NOT NULL, 
	date_to DATE NOT NULL, 
	run_date DATE, 
	total_amount FLOAT, 
	status VARCHAR(20), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_personal_expense
CREATE TABLE IF NOT EXISTS hdc_personal_expense (
	id BIGSERIAL NOT NULL, 
	beneficiary_name VARCHAR(100) NOT NULL, 
	beneficiary_type VARCHAR(50), 
	beneficiary_id BIGINT, 
	date DATE, 
	category VARCHAR(80), 
	amount FLOAT, 
	remarks VARCHAR(250), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_personal_expense_category
CREATE TABLE IF NOT EXISTS hdc_personal_expense_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	description VARCHAR(250), 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- hdc_project
CREATE TABLE IF NOT EXISTS hdc_project (
	id BIGSERIAL NOT NULL, 
	project_code VARCHAR(20) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	client VARCHAR(100), 
	client_party_id BIGINT, 
	client_phone VARCHAR(30), 
	location VARCHAR(200), 
	total_constructed_sqft FLOAT, 
	owner_rate_per_sqft FLOAT, 
	owner_lump_sum FLOAT, 
	contract_type VARCHAR(20), 
	start_date DATE, 
	status VARCHAR(20), 
	estimation_id BIGINT, 
	budget_total FLOAT, 
	planned_start DATE, 
	planned_end DATE, 
	share_token VARCHAR(48), 
	share_enabled BOOLEAN NOT NULL, 
	share_show_materials BOOLEAN NOT NULL, 
	share_show_workforce BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (project_code)
);

-- hdc_purchase
CREATE TABLE IF NOT EXISTS hdc_purchase (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	material_id BIGINT NOT NULL, 
	entry_type VARCHAR(20), 
	date DATE, 
	qty FLOAT, 
	rate FLOAT, 
	total FLOAT, 
	supplier_name VARCHAR(120), 
	return_ref VARCHAR(80), 
	return_reason VARCHAR(200), 
	approved_by VARCHAR(100), 
	notes VARCHAR(200), 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_purchase_v2
CREATE TABLE IF NOT EXISTS hdc_purchase_v2 (
	id BIGSERIAL NOT NULL, 
	supplier_id BIGINT NOT NULL, 
	material_id BIGINT NOT NULL, 
	category_id BIGINT, 
	unit_price FLOAT, 
	quantity FLOAT, 
	total_amount FLOAT, 
	payment_status VARCHAR(20), 
	date DATE, 
	notes VARCHAR(300), 
	challan_no VARCHAR(80), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_runtime_flag
CREATE TABLE IF NOT EXISTS hdc_runtime_flag (
	key VARCHAR(80) NOT NULL, 
	value TEXT, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (key)
);

-- hdc_shared_expense
CREATE TABLE IF NOT EXISTS hdc_shared_expense (
	id BIGSERIAL NOT NULL, 
	date DATE, 
	title VARCHAR(160) NOT NULL, 
	category VARCHAR(80), 
	total_amount FLOAT, 
	total_amount_minor BIGINT, 
	payer_party_id BIGINT, 
	paid_from_account_id BIGINT, 
	cf_entry_id BIGINT, 
	txn_id BIGINT, 
	split_mode VARCHAR(12), 
	reference VARCHAR(120), 
	idempotency_key VARCHAR(64), 
	note VARCHAR(400), 
	is_void BOOLEAN, 
	void_reason VARCHAR(300), 
	voided_by VARCHAR(80), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_by VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_shared_party
CREATE TABLE IF NOT EXISTS hdc_shared_party (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	short_code VARCHAR(20), 
	kind VARCHAR(20), 
	account_id BIGINT, 
	is_default BOOLEAN, 
	sort_order INTEGER, 
	status VARCHAR(20), 
	note VARCHAR(250), 
	created_by VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- hdc_shared_settlement
CREATE TABLE IF NOT EXISTS hdc_shared_settlement (
	id BIGSERIAL NOT NULL, 
	date DATE, 
	from_party_id BIGINT NOT NULL, 
	to_party_id BIGINT, 
	to_account_id BIGINT, 
	amount FLOAT, 
	amount_minor BIGINT, 
	note VARCHAR(300), 
	cf_entry_id BIGINT, 
	txn_id BIGINT, 
	is_void BOOLEAN, 
	void_reason VARCHAR(300), 
	voided_by VARCHAR(80), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_by VARCHAR(80), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_shared_share
CREATE TABLE IF NOT EXISTS hdc_shared_share (
	id BIGSERIAL NOT NULL, 
	expense_id BIGINT NOT NULL, 
	party_id BIGINT NOT NULL, 
	amount FLOAT, 
	amount_minor BIGINT, 
	percent_bp INTEGER, 
	position INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_shared_share_expense_party UNIQUE (expense_id, party_id)
);

-- hdc_staff_allowance
CREATE TABLE IF NOT EXISTS hdc_staff_allowance (
	id BIGSERIAL NOT NULL, 
	staff_id BIGINT NOT NULL, 
	category_id BIGINT NOT NULL, 
	amount FLOAT, 
	effective_date DATE, 
	is_active BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_stage
CREATE TABLE IF NOT EXISTS hdc_stage (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT NOT NULL, 
	definition_id BIGINT, 
	name VARCHAR(120) NOT NULL, 
	status VARCHAR(30), 
	estimated_cost FLOAT, 
	progress FLOAT, 
	execution_mode VARCHAR(20), 
	assigned_subcontractor_id BIGINT, 
	start_date DATE, 
	end_date DATE, 
	contract_basis VARCHAR(30), 
	rate_per_sqft FLOAT, 
	discount_per_sqft FLOAT, 
	qty_sqft FLOAT, 
	lump_sum_value FLOAT, 
	original_contract_basis VARCHAR(30), 
	original_rate_per_sqft FLOAT, 
	original_discount_per_sqft FLOAT, 
	original_qty_sqft FLOAT, 
	original_lump_sum_value FLOAT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_stage_definition
CREATE TABLE IF NOT EXISTS hdc_stage_definition (
	id BIGSERIAL NOT NULL, 
	project_id BIGINT, 
	name VARCHAR(120) NOT NULL, 
	default_order INTEGER, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_stage_definition_project_name UNIQUE (project_id, name)
);

-- hdc_stage_drawing
CREATE TABLE IF NOT EXISTS hdc_stage_drawing (
	id BIGSERIAL NOT NULL, 
	stage_id BIGINT NOT NULL, 
	original_name VARCHAR(255) NOT NULL, 
	stored_name VARCHAR(255) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (stored_name)
);

-- hdc_stage_rate_history
CREATE TABLE IF NOT EXISTS hdc_stage_rate_history (
	id BIGSERIAL NOT NULL, 
	stage_id BIGINT NOT NULL, 
	changed_at DATE, 
	old_contract_basis VARCHAR(30), 
	new_contract_basis VARCHAR(30), 
	old_rate_per_sqft FLOAT, 
	new_rate_per_sqft FLOAT, 
	old_discount_per_sqft FLOAT, 
	new_discount_per_sqft FLOAT, 
	old_qty_sqft FLOAT, 
	new_qty_sqft FLOAT, 
	old_lump_sum_value FLOAT, 
	new_lump_sum_value FLOAT, 
	reason TEXT, 
	PRIMARY KEY (id)
);

-- hdc_subcontract_attendance
CREATE TABLE IF NOT EXISTS hdc_subcontract_attendance (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	date DATE NOT NULL, 
	present_count INTEGER, 
	work_done_pct FLOAT, 
	notes VARCHAR(250), 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_subcontract_attendance_sub_date UNIQUE (subcontractor_id, date)
);

-- hdc_subcontract_event
CREATE TABLE IF NOT EXISTS hdc_subcontract_event (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	project_id BIGINT, 
	stage_id BIGINT, 
	actor_user_id BIGINT, 
	event_type VARCHAR(40) NOT NULL, 
	from_value VARCHAR(250), 
	to_value VARCHAR(250), 
	amount FLOAT, 
	notes VARCHAR(300), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_subcontract_labour_attendance
CREATE TABLE IF NOT EXISTS hdc_subcontract_labour_attendance (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	project_id BIGINT, 
	stage_id BIGINT NOT NULL, 
	worker_id BIGINT, 
	date DATE NOT NULL, 
	labour_count INTEGER, 
	wage_rate FLOAT, 
	total_labour_paid FLOAT, 
	attendance_status VARCHAR(20), 
	working_hours FLOAT, 
	overtime_hours FLOAT, 
	notes VARCHAR(250), 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_sub_labour_sub_stage_worker_date UNIQUE (subcontractor_id, stage_id, worker_id, date)
);

-- hdc_subcontract_labour_payment
CREATE TABLE IF NOT EXISTS hdc_subcontract_labour_payment (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	worker_id BIGINT NOT NULL, 
	amount FLOAT, 
	date DATE, 
	notes VARCHAR(250), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_subcontract_labour_worker
CREATE TABLE IF NOT EXISTS hdc_subcontract_labour_worker (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	phone VARCHAR(30), 
	trade VARCHAR(80), 
	daily_wage FLOAT, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_subcontract_payment
CREATE TABLE IF NOT EXISTS hdc_subcontract_payment (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	project_id BIGINT, 
	stage_id BIGINT, 
	entry_type VARCHAR(20), 
	amount FLOAT, 
	date DATE, 
	notes VARCHAR(200), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_subcontract_team_attendance
CREATE TABLE IF NOT EXISTS hdc_subcontract_team_attendance (
	id BIGSERIAL NOT NULL, 
	subcontractor_id BIGINT NOT NULL, 
	project_id BIGINT, 
	stage_id BIGINT, 
	worker_type VARCHAR(80) NOT NULL, 
	date DATE NOT NULL, 
	period_from DATE, 
	period_to DATE, 
	days_count INTEGER, 
	workers_count INTEGER, 
	wage_rate FLOAT, 
	total_amount FLOAT, 
	total_manual BOOLEAN, 
	notes VARCHAR(250), 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_subcontractor
CREATE TABLE IF NOT EXISTS hdc_subcontractor (
	id BIGSERIAL NOT NULL, 
	subcontractor_code VARCHAR(20), 
	project_id BIGINT, 
	stage_id BIGINT, 
	name VARCHAR(255) NOT NULL, 
	phone VARCHAR(30), 
	work_type VARCHAR(100), 
	contract_type VARCHAR(20), 
	rate_per_sqft FLOAT, 
	total_sqft FLOAT, 
	lump_sum_amount FLOAT, 
	retention_percentage FLOAT, 
	work_done_percentage FLOAT, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (subcontractor_code)
);

-- hdc_supplier
CREATE TABLE IF NOT EXISTS hdc_supplier (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	phone VARCHAR(30), 
	address VARCHAR(250), 
	email VARCHAR(120), 
	status VARCHAR(20), 
	is_void BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_supplier_category
CREATE TABLE IF NOT EXISTS hdc_supplier_category (
	id BIGSERIAL NOT NULL, 
	supplier_id BIGINT NOT NULL, 
	category_id BIGINT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_supplier_ledger
CREATE TABLE IF NOT EXISTS hdc_supplier_ledger (
	id BIGSERIAL NOT NULL, 
	supplier_id BIGINT NOT NULL, 
	entry_type VARCHAR(20) NOT NULL, 
	amount FLOAT, 
	reference_type VARCHAR(50), 
	reference_id BIGINT, 
	note VARCHAR(300), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_supplier_site
CREATE TABLE IF NOT EXISTS hdc_supplier_site (
	id BIGSERIAL NOT NULL, 
	supplier_id BIGINT NOT NULL, 
	project_id BIGINT NOT NULL, 
	note VARCHAR(200), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_time_entry
CREATE TABLE IF NOT EXISTS hdc_time_entry (
	id BIGSERIAL NOT NULL, 
	worker_id BIGINT NOT NULL, 
	project_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	check_in TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	check_out TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	hours FLOAT, 
	overtime FLOAT, 
	qty_sqft FLOAT, 
	wage_calculated FLOAT, 
	legacy_calc BOOLEAN, 
	attendance_id BIGINT, 
	attendance_day_id BIGINT, 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	activity_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_tool
CREATE TABLE IF NOT EXISTS hdc_tool (
	id BIGSERIAL NOT NULL, 
	tool_code VARCHAR(30) NOT NULL, 
	name VARCHAR(150) NOT NULL, 
	image_path VARCHAR(255), 
	category_id BIGINT, 
	description VARCHAR(500), 
	unit VARCHAR(30), 
	total_quantity FLOAT, 
	purchase_cost FLOAT, 
	rental_rate_per_day FLOAT, 
	condition VARCHAR(30), 
	status VARCHAR(30), 
	is_void BOOLEAN, 
	void_reason VARCHAR(300), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (tool_code)
);

-- hdc_tool_audit
CREATE TABLE IF NOT EXISTS hdc_tool_audit (
	id BIGSERIAL NOT NULL, 
	audit_code VARCHAR(30) NOT NULL, 
	audit_date DATE, 
	loc_type VARCHAR(20), 
	project_id BIGINT, 
	stage_id BIGINT, 
	customer_name VARCHAR(150), 
	location_label VARCHAR(300), 
	counter_name VARCHAR(150), 
	reference VARCHAR(120), 
	notes VARCHAR(500), 
	status VARCHAR(20), 
	total_lines FLOAT, 
	counted_lines FLOAT, 
	discrepancy_lines FLOAT, 
	shortage_qty FLOAT, 
	overage_qty FLOAT, 
	damaged_qty FLOAT, 
	write_off_value FLOAT, 
	adjusted_lines FLOAT, 
	adjusted_at TIMESTAMP WITHOUT TIME ZONE, 
	void_reason VARCHAR(250), 
	is_void BOOLEAN, 
	created_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (audit_code)
);

-- hdc_tool_audit_line
CREATE TABLE IF NOT EXISTS hdc_tool_audit_line (
	id BIGSERIAL NOT NULL, 
	audit_id BIGINT NOT NULL, 
	tool_id BIGINT NOT NULL, 
	tool_name VARCHAR(150), 
	tool_code VARCHAR(30), 
	unit VARCHAR(30), 
	book_qty FLOAT, 
	counted_qty FLOAT, 
	damaged_qty FLOAT, 
	variance FLOAT, 
	status VARCHAR(20), 
	adjusted_qty FLOAT, 
	adjust_reason VARCHAR(30), 
	scrap_id BIGINT, 
	notes VARCHAR(300), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	adjusted_at TIMESTAMP WITHOUT TIME ZONE, 
	adjusted_by INTEGER, 
	PRIMARY KEY (id)
);

-- hdc_tool_category
CREATE TABLE IF NOT EXISTS hdc_tool_category (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	description VARCHAR(300), 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- hdc_tool_movement_log
CREATE TABLE IF NOT EXISTS hdc_tool_movement_log (
	id BIGSERIAL NOT NULL, 
	tool_id BIGINT NOT NULL, 
	rental_id BIGINT, 
	transfer_id BIGINT, 
	return_id BIGINT, 
	movement_type VARCHAR(30), 
	from_location_label VARCHAR(300), 
	to_location_label VARCHAR(300), 
	qty FLOAT, 
	timestamp TIMESTAMP WITHOUT TIME ZONE, 
	notes VARCHAR(500), 
	PRIMARY KEY (id)
);

-- hdc_tool_purchase
CREATE TABLE IF NOT EXISTS hdc_tool_purchase (
	id BIGSERIAL NOT NULL, 
	purchase_code VARCHAR(30) NOT NULL, 
	tool_id BIGINT NOT NULL, 
	purchase_date DATE, 
	qty FLOAT, 
	unit_cost FLOAT, 
	total_cost FLOAT, 
	supplier VARCHAR(150), 
	reference VARCHAR(120), 
	notes VARCHAR(300), 
	is_opening_stock BOOLEAN, 
	created_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (purchase_code)
);

-- hdc_tool_rental
CREATE TABLE IF NOT EXISTS hdc_tool_rental (
	id BIGSERIAL NOT NULL, 
	rental_code VARCHAR(30) NOT NULL, 
	renter_type VARCHAR(20), 
	project_id BIGINT, 
	stage_id BIGINT, 
	customer_name VARCHAR(150), 
	customer_phone VARCHAR(40), 
	customer_address VARCHAR(300), 
	rental_date DATE, 
	expected_return_date DATE, 
	billing_type VARCHAR(30), 
	billing_notes VARCHAR(300), 
	total_rented_qty FLOAT, 
	total_amount FLOAT, 
	total_paid FLOAT, 
	total_discount FLOAT, 
	total_returned_qty FLOAT, 
	status VARCHAR(30), 
	payment_status VARCHAR(30), 
	notes TEXT, 
	created_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	is_void BOOLEAN, 
	void_reason VARCHAR(300), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	voided_by INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (rental_code)
);

-- hdc_tool_rental_account_txn
CREATE TABLE IF NOT EXISTS hdc_tool_rental_account_txn (
	id BIGSERIAL NOT NULL, 
	payment_id BIGINT NOT NULL, 
	account_txn_id BIGINT NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_tool_rental_discount
CREATE TABLE IF NOT EXISTS hdc_tool_rental_discount (
	id BIGSERIAL NOT NULL, 
	discount_code VARCHAR(30) NOT NULL, 
	rental_id BIGINT NOT NULL, 
	payment_id BIGINT, 
	return_id BIGINT, 
	discount_date DATE, 
	amount FLOAT, 
	reason VARCHAR(40), 
	notes VARCHAR(500), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	created_by INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (discount_code)
);

-- hdc_tool_rental_item
CREATE TABLE IF NOT EXISTS hdc_tool_rental_item (
	id BIGSERIAL NOT NULL, 
	rental_id BIGINT NOT NULL, 
	tool_id BIGINT NOT NULL, 
	qty_rented FLOAT, 
	qty_returned FLOAT, 
	qty_pending FLOAT, 
	rate FLOAT, 
	amount FLOAT, 
	notes VARCHAR(300), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_tool_rental_payment
CREATE TABLE IF NOT EXISTS hdc_tool_rental_payment (
	id BIGSERIAL NOT NULL, 
	rental_id BIGINT NOT NULL, 
	return_id BIGINT, 
	payment_date DATE, 
	amount FLOAT, 
	discount FLOAT, 
	payment_mode VARCHAR(30), 
	received_to_account_id BIGINT, 
	reference VARCHAR(120), 
	notes VARCHAR(300), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	created_by INTEGER, 
	PRIMARY KEY (id)
);

-- hdc_tool_rental_return
CREATE TABLE IF NOT EXISTS hdc_tool_rental_return (
	id BIGSERIAL NOT NULL, 
	rental_id BIGINT NOT NULL, 
	return_date DATE, 
	return_type VARCHAR(20), 
	payment_type VARCHAR(20), 
	total_tools_returned FLOAT, 
	amount_paid FLOAT, 
	notes VARCHAR(500), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	created_by INTEGER, 
	PRIMARY KEY (id)
);

-- hdc_tool_rental_return_item
CREATE TABLE IF NOT EXISTS hdc_tool_rental_return_item (
	id BIGSERIAL NOT NULL, 
	return_id BIGINT NOT NULL, 
	rental_item_id BIGINT NOT NULL, 
	tool_id BIGINT NOT NULL, 
	qty_returned FLOAT, 
	condition_notes VARCHAR(300), 
	from_location_key VARCHAR(120), 
	PRIMARY KEY (id)
);

-- hdc_tool_rental_transfer
CREATE TABLE IF NOT EXISTS hdc_tool_rental_transfer (
	id BIGSERIAL NOT NULL, 
	rental_id BIGINT NOT NULL, 
	from_type VARCHAR(20), 
	from_project_id BIGINT, 
	from_stage_id BIGINT, 
	from_customer_name VARCHAR(150), 
	from_location_label VARCHAR(300), 
	to_type VARCHAR(20), 
	to_project_id BIGINT, 
	to_stage_id BIGINT, 
	to_customer_name VARCHAR(150), 
	to_location_label VARCHAR(300), 
	to_rental_id BIGINT, 
	closes_rental BOOLEAN, 
	qty_transferred FLOAT, 
	transfer_date DATE, 
	notes VARCHAR(500), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	created_by INTEGER, 
	PRIMARY KEY (id)
);

-- hdc_tool_rental_transfer_item
CREATE TABLE IF NOT EXISTS hdc_tool_rental_transfer_item (
	id BIGSERIAL NOT NULL, 
	transfer_id BIGINT NOT NULL, 
	rental_item_id BIGINT NOT NULL, 
	tool_id BIGINT NOT NULL, 
	qty_transferred FLOAT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_tool_scrap
CREATE TABLE IF NOT EXISTS hdc_tool_scrap (
	id BIGSERIAL NOT NULL, 
	scrap_code VARCHAR(30) NOT NULL, 
	tool_id BIGINT NOT NULL, 
	scrap_date DATE, 
	qty FLOAT, 
	reason VARCHAR(30), 
	unit_cost FLOAT, 
	value_written_off FLOAT, 
	reference VARCHAR(120), 
	notes VARCHAR(300), 
	created_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (scrap_code)
);

-- hdc_tool_serial
CREATE TABLE IF NOT EXISTS hdc_tool_serial (
	id BIGSERIAL NOT NULL, 
	serial_number VARCHAR(80) NOT NULL, 
	tool_id BIGINT NOT NULL, 
	image_path VARCHAR(255), 
	is_in_store BOOLEAN, 
	is_scrapped BOOLEAN, 
	current_rental_id BIGINT, 
	current_rental_item_id BIGINT, 
	current_location_label VARCHAR(300), 
	status VARCHAR(30), 
	condition VARCHAR(30), 
	notes VARCHAR(300), 
	created_by INTEGER, 
	updated_by INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_tool_serial UNIQUE (tool_id, serial_number)
);

-- hdc_tool_serial_movement
CREATE TABLE IF NOT EXISTS hdc_tool_serial_movement (
	id BIGSERIAL NOT NULL, 
	serial_id BIGINT NOT NULL, 
	rental_id BIGINT, 
	transfer_id BIGINT, 
	return_id BIGINT, 
	movement_type VARCHAR(30), 
	from_location_label VARCHAR(300), 
	to_location_label VARCHAR(300), 
	notes VARCHAR(500), 
	timestamp TIMESTAMP WITHOUT TIME ZONE, 
	created_by INTEGER, 
	PRIMARY KEY (id)
);

-- hdc_usage_log_v2
CREATE TABLE IF NOT EXISTS hdc_usage_log_v2 (
	id BIGSERIAL NOT NULL, 
	purchase_id BIGINT, 
	material_id BIGINT NOT NULL, 
	project_id BIGINT NOT NULL, 
	stage_id BIGINT, 
	quantity FLOAT, 
	cost FLOAT, 
	date DATE, 
	notes VARCHAR(300), 
	is_void BOOLEAN, 
	void_reason VARCHAR(250), 
	voided_at TIMESTAMP WITHOUT TIME ZONE, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_user
CREATE TABLE IF NOT EXISTS hdc_user (
	id BIGSERIAL NOT NULL, 
	username VARCHAR(80) NOT NULL, 
	supabase_id VARCHAR(36), 
	auth_email VARCHAR(255), 
	role VARCHAR(20), 
	is_active BOOLEAN NOT NULL, 
	auth_version INTEGER NOT NULL, 
	permissions_json TEXT, 
	stage_scope_enabled BOOLEAN NOT NULL, 
	allowed_stage_ids_json TEXT, 
	write_stage_ids_json TEXT, 
	record_scope_enabled BOOLEAN NOT NULL, 
	record_permissions_json TEXT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (username), 
	UNIQUE (supabase_id), 
	UNIQUE (auth_email)
);

-- hdc_user_activity
CREATE TABLE IF NOT EXISTS hdc_user_activity (
	id BIGSERIAL NOT NULL, 
	user_id BIGINT, 
	username VARCHAR(80), 
	event_type VARCHAR(20) NOT NULL, 
	entity_type VARCHAR(80) NOT NULL, 
	entity_id VARCHAR(80), 
	changed_fields TEXT, 
	summary VARCHAR(500), 
	request_path VARCHAR(255), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_worker
CREATE TABLE IF NOT EXISTS hdc_worker (
	id BIGSERIAL NOT NULL, 
	worker_code VARCHAR(20) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	role_type VARCHAR(50), 
	base_daily_wage FLOAT, 
	wage_type VARCHAR(20), 
	hourly_rate FLOAT, 
	rate_per_sqft FLOAT, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (worker_code)
);

-- hdc_worker_rate
CREATE TABLE IF NOT EXISTS hdc_worker_rate (
	id BIGSERIAL NOT NULL, 
	worker_id BIGINT NOT NULL, 
	wage_type VARCHAR(20), 
	rate FLOAT, 
	effective_from DATE, 
	reason TEXT, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

-- hdc_worker_trade
CREATE TABLE IF NOT EXISTS hdc_worker_trade (
	id BIGSERIAL NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	active_status BOOLEAN, 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

-- ORM indexes (including expression and partial indexes).
-- IF NOT EXISTS keeps regenerated deployments idempotent.
CREATE INDEX IF NOT EXISTS ix_hdc_account_channel ON hdc_account (channel);
CREATE INDEX IF NOT EXISTS ix_hdc_account_class_account_type ON hdc_account (class_account_type);
CREATE INDEX IF NOT EXISTS ix_hdc_account_class_category ON hdc_account (class_category);
CREATE INDEX IF NOT EXISTS ix_hdc_account_class_subcategory ON hdc_account (class_subcategory);
CREATE INDEX IF NOT EXISTS ix_hdc_account_linked_entity_type ON hdc_account (linked_entity_type);
CREATE INDEX IF NOT EXISTS ix_hdc_account_intent_rule_is_active ON hdc_account_intent_rule (is_active);
CREATE UNIQUE INDEX IF NOT EXISTS ix_hdc_account_intent_rule_tx_type ON hdc_account_intent_rule (tx_type);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_account_id ON hdc_account_reconciliation (account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_adjustment_transaction_id ON hdc_account_reconciliation (adjustment_transaction_id);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_created_at ON hdc_account_reconciliation (created_at);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_difference_type ON hdc_account_reconciliation (difference_type);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_previous_reconciliation_id ON hdc_account_reconciliation (previous_reconciliation_id);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_reconciliation_date ON hdc_account_reconciliation (reconciliation_date);
CREATE INDEX IF NOT EXISTS ix_hdc_account_reconciliation_status ON hdc_account_reconciliation (status);
CREATE INDEX IF NOT EXISTS ix_hdc_account_txn_idempotency_key ON hdc_account_txn (idempotency_key);
CREATE INDEX IF NOT EXISTS ix_hdc_account_txn_reconciliation_id ON hdc_account_txn (reconciliation_id);
CREATE INDEX IF NOT EXISTS ix_hdc_account_txn_reversal_of_txn_id ON hdc_account_txn (reversal_of_txn_id);
CREATE INDEX IF NOT EXISTS ix_hdc_account_txn_reversed_by_txn_id ON hdc_account_txn (reversed_by_txn_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_hdc_cash_day_lock_lock_date ON hdc_cash_day_lock (lock_date);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_day_position_account_id ON hdc_cash_day_position (account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_day_position_is_locked ON hdc_cash_day_position (is_locked);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_day_position_position_date ON hdc_cash_day_position (position_date);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_category_direction ON hdc_cash_flow_category (direction);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_category_is_active ON hdc_cash_flow_category (is_active);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_category_loan_effect ON hdc_cash_flow_category (loan_effect);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_category_name ON hdc_cash_flow_category (name);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_category_project_effect ON hdc_cash_flow_category (project_effect);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_account_id ON hdc_cash_flow_entry (account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_account_tx_id ON hdc_cash_flow_entry (account_tx_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_amends_entry_id ON hdc_cash_flow_entry (amends_entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_amount_minor ON hdc_cash_flow_entry (amount_minor);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_category_id ON hdc_cash_flow_entry (category_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_created_at ON hdc_cash_flow_entry (created_at);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_created_by ON hdc_cash_flow_entry (created_by);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_date_posted ON hdc_cash_flow_entry (date_posted);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_destination_account_id ON hdc_cash_flow_entry (destination_account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_direction ON hdc_cash_flow_entry (direction);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_idempotency_key ON hdc_cash_flow_entry (idempotency_key);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_is_void ON hdc_cash_flow_entry (is_void);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_note ON hdc_cash_flow_entry (note);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_party_id ON hdc_cash_flow_entry (party_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_party_name ON hdc_cash_flow_entry (party_name);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_party_type ON hdc_cash_flow_entry (party_type);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_project_id ON hdc_cash_flow_entry (project_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_reconciliation_id ON hdc_cash_flow_entry (reconciliation_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_reference ON hdc_cash_flow_entry (reference);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_source_id ON hdc_cash_flow_entry (source_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_source_type ON hdc_cash_flow_entry (source_type);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_stage_id ON hdc_cash_flow_entry (stage_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_subcategory_id ON hdc_cash_flow_entry (subcategory_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_superseded_by_entry_id ON hdc_cash_flow_entry (superseded_by_entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_updated_at ON hdc_cash_flow_entry (updated_at);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_audit_action ON hdc_cash_flow_entry_audit (action);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_audit_changed_at ON hdc_cash_flow_entry_audit (changed_at);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_entry_audit_entry_id ON hdc_cash_flow_entry_audit (entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_party_category_id ON hdc_cash_flow_party (category_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_party_is_active ON hdc_cash_flow_party (is_active);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_party_name ON hdc_cash_flow_party (name);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_party_party_type ON hdc_cash_flow_party (party_type);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_subcategory_category_id ON hdc_cash_flow_subcategory (category_id);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_subcategory_is_active ON hdc_cash_flow_subcategory (is_active);
CREATE INDEX IF NOT EXISTS ix_hdc_cash_flow_subcategory_name ON hdc_cash_flow_subcategory (name);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_account_id ON hdc_loan (account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_created_at ON hdc_loan (created_at);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_created_by ON hdc_loan (created_by);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_direction ON hdc_loan (direction);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_due_date ON hdc_loan (due_date);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_loan_code ON hdc_loan (loan_code);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_party_account_id ON hdc_loan (party_account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_party_id ON hdc_loan (party_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_party_name ON hdc_loan (party_name);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_party_type ON hdc_loan (party_type);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_principal_minor ON hdc_loan (principal_minor);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_start_date ON hdc_loan (start_date);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_status ON hdc_loan (status);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_account_id ON hdc_loan_movement (account_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_account_txn_id ON hdc_loan_movement (account_txn_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_amount_minor ON hdc_loan_movement (amount_minor);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_cash_flow_entry_id ON hdc_loan_movement (cash_flow_entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_created_at ON hdc_loan_movement (created_at);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_created_by ON hdc_loan_movement (created_by);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_date ON hdc_loan_movement (date);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_is_void ON hdc_loan_movement (is_void);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_kind ON hdc_loan_movement (kind);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_loan_id ON hdc_loan_movement (loan_id);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_reference ON hdc_loan_movement (reference);
CREATE INDEX IF NOT EXISTS ix_hdc_loan_movement_source_type ON hdc_loan_movement (source_type);
CREATE INDEX IF NOT EXISTS ix_hdc_material_subcategory_category_id ON hdc_material_subcategory (category_id);
CREATE INDEX IF NOT EXISTS ix_hdc_owner_payment_source_entry_id ON hdc_owner_payment (source_entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_party_category_is_active ON hdc_party_category (is_active);
CREATE UNIQUE INDEX IF NOT EXISTS ix_hdc_party_category_key ON hdc_party_category (key);
CREATE INDEX IF NOT EXISTS ix_hdc_party_category_name ON hdc_party_category (name);
CREATE INDEX IF NOT EXISTS ix_hdc_project_client_party_id ON hdc_project (client_party_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_hdc_project_share_token ON hdc_project (share_token);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_category ON hdc_shared_expense (category);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_cf_entry_id ON hdc_shared_expense (cf_entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_date ON hdc_shared_expense (date);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_idempotency_key ON hdc_shared_expense (idempotency_key);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_is_void ON hdc_shared_expense (is_void);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_payer_party_id ON hdc_shared_expense (payer_party_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_expense_txn_id ON hdc_shared_expense (txn_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_settlement_cf_entry_id ON hdc_shared_settlement (cf_entry_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_settlement_date ON hdc_shared_settlement (date);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_settlement_from_party_id ON hdc_shared_settlement (from_party_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_settlement_is_void ON hdc_shared_settlement (is_void);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_settlement_to_party_id ON hdc_shared_settlement (to_party_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_settlement_txn_id ON hdc_shared_settlement (txn_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_share_expense_id ON hdc_shared_share (expense_id);
CREATE INDEX IF NOT EXISTS ix_hdc_shared_share_party_id ON hdc_shared_share (party_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_audit_project_id ON hdc_tool_audit (project_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_audit_line_audit_id ON hdc_tool_audit_line (audit_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_audit_line_tool_id ON hdc_tool_audit_line (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_movement_log_rental_id ON hdc_tool_movement_log (rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_movement_log_timestamp ON hdc_tool_movement_log (timestamp);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_movement_log_tool_id ON hdc_tool_movement_log (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_purchase_tool_id ON hdc_tool_purchase (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_account_txn_account_txn_id ON hdc_tool_rental_account_txn (account_txn_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_account_txn_payment_id ON hdc_tool_rental_account_txn (payment_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_discount_payment_id ON hdc_tool_rental_discount (payment_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_discount_rental_id ON hdc_tool_rental_discount (rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_discount_return_id ON hdc_tool_rental_discount (return_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_item_rental_id ON hdc_tool_rental_item (rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_item_tool_id ON hdc_tool_rental_item (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_payment_rental_id ON hdc_tool_rental_payment (rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_return_rental_id ON hdc_tool_rental_return (rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_return_item_rental_item_id ON hdc_tool_rental_return_item (rental_item_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_return_item_return_id ON hdc_tool_rental_return_item (return_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_transfer_rental_id ON hdc_tool_rental_transfer (rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_transfer_to_rental_id ON hdc_tool_rental_transfer (to_rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_transfer_item_rental_item_id ON hdc_tool_rental_transfer_item (rental_item_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_transfer_item_tool_id ON hdc_tool_rental_transfer_item (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_rental_transfer_item_transfer_id ON hdc_tool_rental_transfer_item (transfer_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_scrap_tool_id ON hdc_tool_scrap (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_serial_current_rental_id ON hdc_tool_serial (current_rental_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_serial_tool_id ON hdc_tool_serial (tool_id);
CREATE INDEX IF NOT EXISTS ix_hdc_tool_serial_movement_serial_id ON hdc_tool_serial_movement (serial_id);

-- Foreign keys, added after table creation to support cyclic references.
-- Each named constraint is guarded so this script can be re-run.
DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_reconciliation'::regclass
      AND conname = 'fk_hdc_account_reconciliation_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_account_reconciliation ADD CONSTRAINT fk_hdc_account_reconciliation_account_id_hdc_account FOREIGN KEY(account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_reconciliation'::regclass
      AND conname = 'fk_hdc_account_reconciliation_previous_reconciliation_i'
  ) THEN
    ALTER TABLE hdc_account_reconciliation ADD CONSTRAINT fk_hdc_account_reconciliation_previous_reconciliation_i FOREIGN KEY(previous_reconciliation_id) REFERENCES hdc_account_reconciliation (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_executed_by_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_executed_by_account_id_hdc_account FOREIGN KEY(executed_by_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_from_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_from_account_id_hdc_account FOREIGN KEY(from_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_reconciliation_id_hdc_account_reconc'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_reconciliation_id_hdc_account_reconc FOREIGN KEY(reconciliation_id) REFERENCES hdc_account_reconciliation (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_reversal_of_txn_id_hdc_account_txn'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_reversal_of_txn_id_hdc_account_txn FOREIGN KEY(reversal_of_txn_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_reversed_by_txn_id_hdc_account_txn'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_reversed_by_txn_id_hdc_account_txn FOREIGN KEY(reversed_by_txn_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_account_txn'::regclass
      AND conname = 'fk_hdc_account_txn_to_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_account_txn ADD CONSTRAINT fk_hdc_account_txn_to_account_id_hdc_account FOREIGN KEY(to_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_activity_log'::regclass
      AND conname = 'fk_hdc_activity_log_user_id_hdc_user'
  ) THEN
    ALTER TABLE hdc_activity_log ADD CONSTRAINT fk_hdc_activity_log_user_id_hdc_user FOREIGN KEY(user_id) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_alert'::regclass
      AND conname = 'fk_hdc_alert_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_alert ADD CONSTRAINT fk_hdc_alert_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_alert'::regclass
      AND conname = 'fk_hdc_alert_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_alert ADD CONSTRAINT fk_hdc_alert_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_attendance'::regclass
      AND conname = 'fk_hdc_attendance_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_attendance ADD CONSTRAINT fk_hdc_attendance_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_attendance'::regclass
      AND conname = 'fk_hdc_attendance_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_attendance ADD CONSTRAINT fk_hdc_attendance_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_attendance'::regclass
      AND conname = 'fk_hdc_attendance_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_attendance ADD CONSTRAINT fk_hdc_attendance_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_attendance_day'::regclass
      AND conname = 'fk_hdc_attendance_day_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_attendance_day ADD CONSTRAINT fk_hdc_attendance_day_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_attendance_mark'::regclass
      AND conname = 'fk_hdc_attendance_mark_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_attendance_mark ADD CONSTRAINT fk_hdc_attendance_mark_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_day_position'::regclass
      AND conname = 'fk_hdc_cash_day_position_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_cash_day_position ADD CONSTRAINT fk_hdc_cash_day_position_account_id_hdc_account FOREIGN KEY(account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_account_id_hdc_account FOREIGN KEY(account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_account_tx_id_hdc_account_txn'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_account_tx_id_hdc_account_txn FOREIGN KEY(account_tx_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_amends_entry_id_hdc_cash_flow_en'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_amends_entry_id_hdc_cash_flow_en FOREIGN KEY(amends_entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_category_id_hdc_cash_flow_catego'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_category_id_hdc_cash_flow_catego FOREIGN KEY(category_id) REFERENCES hdc_cash_flow_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_destination_account_id_hdc_accou'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_destination_account_id_hdc_accou FOREIGN KEY(destination_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_party_id_hdc_cash_flow_party'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_party_id_hdc_cash_flow_party FOREIGN KEY(party_id) REFERENCES hdc_cash_flow_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_reconciliation_id_hdc_account_re'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_reconciliation_id_hdc_account_re FOREIGN KEY(reconciliation_id) REFERENCES hdc_account_reconciliation (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_subcategory_id_hdc_cash_flow_sub'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_subcategory_id_hdc_cash_flow_sub FOREIGN KEY(subcategory_id) REFERENCES hdc_cash_flow_subcategory (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_superseded_by_entry_id_hdc_cash_'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry ADD CONSTRAINT fk_hdc_cash_flow_entry_superseded_by_entry_id_hdc_cash_ FOREIGN KEY(superseded_by_entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry_audit'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_audit_entry_id_hdc_cash_flow_ent'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry_audit ADD CONSTRAINT fk_hdc_cash_flow_entry_audit_entry_id_hdc_cash_flow_ent FOREIGN KEY(entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry_item'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_item_entry_id_hdc_cash_flow_entr'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry_item ADD CONSTRAINT fk_hdc_cash_flow_entry_item_entry_id_hdc_cash_flow_entr FOREIGN KEY(entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_entry_item'::regclass
      AND conname = 'fk_hdc_cash_flow_entry_item_subcategory_id_hdc_cash_flo'
  ) THEN
    ALTER TABLE hdc_cash_flow_entry_item ADD CONSTRAINT fk_hdc_cash_flow_entry_item_subcategory_id_hdc_cash_flo FOREIGN KEY(subcategory_id) REFERENCES hdc_cash_flow_subcategory (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_party'::regclass
      AND conname = 'fk_hdc_cash_flow_party_category_id_hdc_party_category'
  ) THEN
    ALTER TABLE hdc_cash_flow_party ADD CONSTRAINT fk_hdc_cash_flow_party_category_id_hdc_party_category FOREIGN KEY(category_id) REFERENCES hdc_party_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_cash_flow_subcategory'::regclass
      AND conname = 'fk_hdc_cash_flow_subcategory_category_id_hdc_cash_flow_'
  ) THEN
    ALTER TABLE hdc_cash_flow_subcategory ADD CONSTRAINT fk_hdc_cash_flow_subcategory_category_id_hdc_cash_flow_ FOREIGN KEY(category_id) REFERENCES hdc_cash_flow_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_delivery'::regclass
      AND conname = 'fk_hdc_delivery_material_id_hdc_material_v2'
  ) THEN
    ALTER TABLE hdc_delivery ADD CONSTRAINT fk_hdc_delivery_material_id_hdc_material_v2 FOREIGN KEY(material_id) REFERENCES hdc_material_v2 (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_delivery'::regclass
      AND conname = 'fk_hdc_delivery_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_delivery ADD CONSTRAINT fk_hdc_delivery_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_delivery'::regclass
      AND conname = 'fk_hdc_delivery_purchase_id_hdc_purchase_v2'
  ) THEN
    ALTER TABLE hdc_delivery ADD CONSTRAINT fk_hdc_delivery_purchase_id_hdc_purchase_v2 FOREIGN KEY(purchase_id) REFERENCES hdc_purchase_v2 (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_delivery'::regclass
      AND conname = 'fk_hdc_delivery_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_delivery ADD CONSTRAINT fk_hdc_delivery_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_estimation'::regclass
      AND conname = 'fk_hdc_estimation_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_estimation ADD CONSTRAINT fk_hdc_estimation_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_estimation_stage'::regclass
      AND conname = 'fk_hdc_estimation_stage_estimation_id_hdc_estimation'
  ) THEN
    ALTER TABLE hdc_estimation_stage ADD CONSTRAINT fk_hdc_estimation_stage_estimation_id_hdc_estimation FOREIGN KEY(estimation_id) REFERENCES hdc_estimation (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_expense'::regclass
      AND conname = 'fk_hdc_expense_category_id_hdc_expense_category'
  ) THEN
    ALTER TABLE hdc_expense ADD CONSTRAINT fk_hdc_expense_category_id_hdc_expense_category FOREIGN KEY(category_id) REFERENCES hdc_expense_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_expense'::regclass
      AND conname = 'fk_hdc_expense_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_expense ADD CONSTRAINT fk_hdc_expense_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_expense'::regclass
      AND conname = 'fk_hdc_expense_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_expense ADD CONSTRAINT fk_hdc_expense_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_expense'::regclass
      AND conname = 'fk_hdc_expense_tip_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_expense ADD CONSTRAINT fk_hdc_expense_tip_worker_id_hdc_worker FOREIGN KEY(tip_worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_labour_ledger'::regclass
      AND conname = 'fk_hdc_labour_ledger_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_labour_ledger ADD CONSTRAINT fk_hdc_labour_ledger_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_labour_ledger'::regclass
      AND conname = 'fk_hdc_labour_ledger_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_labour_ledger ADD CONSTRAINT fk_hdc_labour_ledger_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_labour_ledger'::regclass
      AND conname = 'fk_hdc_labour_ledger_time_entry_id_hdc_time_entry'
  ) THEN
    ALTER TABLE hdc_labour_ledger ADD CONSTRAINT fk_hdc_labour_ledger_time_entry_id_hdc_time_entry FOREIGN KEY(time_entry_id) REFERENCES hdc_time_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_labour_ledger'::regclass
      AND conname = 'fk_hdc_labour_ledger_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_labour_ledger ADD CONSTRAINT fk_hdc_labour_ledger_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_labour_rate_history'::regclass
      AND conname = 'fk_hdc_labour_rate_history_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_labour_rate_history ADD CONSTRAINT fk_hdc_labour_rate_history_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan'::regclass
      AND conname = 'fk_hdc_loan_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_loan ADD CONSTRAINT fk_hdc_loan_account_id_hdc_account FOREIGN KEY(account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan'::regclass
      AND conname = 'fk_hdc_loan_party_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_loan ADD CONSTRAINT fk_hdc_loan_party_account_id_hdc_account FOREIGN KEY(party_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan'::regclass
      AND conname = 'fk_hdc_loan_party_id_hdc_cash_flow_party'
  ) THEN
    ALTER TABLE hdc_loan ADD CONSTRAINT fk_hdc_loan_party_id_hdc_cash_flow_party FOREIGN KEY(party_id) REFERENCES hdc_cash_flow_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan_movement'::regclass
      AND conname = 'fk_hdc_loan_movement_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_loan_movement ADD CONSTRAINT fk_hdc_loan_movement_account_id_hdc_account FOREIGN KEY(account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan_movement'::regclass
      AND conname = 'fk_hdc_loan_movement_account_txn_id_hdc_account_txn'
  ) THEN
    ALTER TABLE hdc_loan_movement ADD CONSTRAINT fk_hdc_loan_movement_account_txn_id_hdc_account_txn FOREIGN KEY(account_txn_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan_movement'::regclass
      AND conname = 'fk_hdc_loan_movement_cash_flow_entry_id_hdc_cash_flow_e'
  ) THEN
    ALTER TABLE hdc_loan_movement ADD CONSTRAINT fk_hdc_loan_movement_cash_flow_entry_id_hdc_cash_flow_e FOREIGN KEY(cash_flow_entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_loan_movement'::regclass
      AND conname = 'fk_hdc_loan_movement_loan_id_hdc_loan'
  ) THEN
    ALTER TABLE hdc_loan_movement ADD CONSTRAINT fk_hdc_loan_movement_loan_id_hdc_loan FOREIGN KEY(loan_id) REFERENCES hdc_loan (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_classification'::regclass
      AND conname = 'fk_hdc_material_classification_category_id_hdc_material'
  ) THEN
    ALTER TABLE hdc_material_classification ADD CONSTRAINT fk_hdc_material_classification_category_id_hdc_material FOREIGN KEY(category_id) REFERENCES hdc_material_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_classification'::regclass
      AND conname = 'fk_hdc_material_classification_subcategory_id_hdc_mater'
  ) THEN
    ALTER TABLE hdc_material_classification ADD CONSTRAINT fk_hdc_material_classification_subcategory_id_hdc_mater FOREIGN KEY(subcategory_id) REFERENCES hdc_material_subcategory (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_subcategory'::regclass
      AND conname = 'fk_hdc_material_subcategory_category_id_hdc_material_ca'
  ) THEN
    ALTER TABLE hdc_material_subcategory ADD CONSTRAINT fk_hdc_material_subcategory_category_id_hdc_material_ca FOREIGN KEY(category_id) REFERENCES hdc_material_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_usage'::regclass
      AND conname = 'fk_hdc_material_usage_material_id_hdc_material'
  ) THEN
    ALTER TABLE hdc_material_usage ADD CONSTRAINT fk_hdc_material_usage_material_id_hdc_material FOREIGN KEY(material_id) REFERENCES hdc_material (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_usage'::regclass
      AND conname = 'fk_hdc_material_usage_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_material_usage ADD CONSTRAINT fk_hdc_material_usage_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_usage'::regclass
      AND conname = 'fk_hdc_material_usage_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_material_usage ADD CONSTRAINT fk_hdc_material_usage_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_material_v2'::regclass
      AND conname = 'fk_hdc_material_v2_category_id_hdc_material_category'
  ) THEN
    ALTER TABLE hdc_material_v2 ADD CONSTRAINT fk_hdc_material_v2_category_id_hdc_material_category FOREIGN KEY(category_id) REFERENCES hdc_material_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_office_expense'::regclass
      AND conname = 'fk_hdc_office_expense_office_staff_id_hdc_office_staff'
  ) THEN
    ALTER TABLE hdc_office_expense ADD CONSTRAINT fk_hdc_office_expense_office_staff_id_hdc_office_staff FOREIGN KEY(office_staff_id) REFERENCES hdc_office_staff (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_office_expense'::regclass
      AND conname = 'fk_hdc_office_expense_office_staff_ledger_id_hdc_office'
  ) THEN
    ALTER TABLE hdc_office_expense ADD CONSTRAINT fk_hdc_office_expense_office_staff_ledger_id_hdc_office FOREIGN KEY(office_staff_ledger_id) REFERENCES hdc_office_staff_ledger (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_office_staff_attendance'::regclass
      AND conname = 'fk_hdc_office_staff_attendance_staff_id_hdc_office_staf'
  ) THEN
    ALTER TABLE hdc_office_staff_attendance ADD CONSTRAINT fk_hdc_office_staff_attendance_staff_id_hdc_office_staf FOREIGN KEY(staff_id) REFERENCES hdc_office_staff (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_office_staff_ledger'::regclass
      AND conname = 'fk_hdc_office_staff_ledger_staff_id_hdc_office_staff'
  ) THEN
    ALTER TABLE hdc_office_staff_ledger ADD CONSTRAINT fk_hdc_office_staff_ledger_staff_id_hdc_office_staff FOREIGN KEY(staff_id) REFERENCES hdc_office_staff (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_owner_payment'::regclass
      AND conname = 'fk_hdc_owner_payment_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_owner_payment ADD CONSTRAINT fk_hdc_owner_payment_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_owner_payment'::regclass
      AND conname = 'fk_hdc_owner_payment_received_to_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_owner_payment ADD CONSTRAINT fk_hdc_owner_payment_received_to_account_id_hdc_account FOREIGN KEY(received_to_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_owner_payment'::regclass
      AND conname = 'fk_hdc_owner_payment_source_entry_id_hdc_cash_flow_entr'
  ) THEN
    ALTER TABLE hdc_owner_payment ADD CONSTRAINT fk_hdc_owner_payment_source_entry_id_hdc_cash_flow_entr FOREIGN KEY(source_entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_payroll_item'::regclass
      AND conname = 'fk_hdc_payroll_item_run_id_hdc_payroll_run'
  ) THEN
    ALTER TABLE hdc_payroll_item ADD CONSTRAINT fk_hdc_payroll_item_run_id_hdc_payroll_run FOREIGN KEY(run_id) REFERENCES hdc_payroll_run (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_payroll_item'::regclass
      AND conname = 'fk_hdc_payroll_item_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_payroll_item ADD CONSTRAINT fk_hdc_payroll_item_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_project'::regclass
      AND conname = 'fk_hdc_project_client_party_id_hdc_cash_flow_party'
  ) THEN
    ALTER TABLE hdc_project ADD CONSTRAINT fk_hdc_project_client_party_id_hdc_cash_flow_party FOREIGN KEY(client_party_id) REFERENCES hdc_cash_flow_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_project'::regclass
      AND conname = 'fk_hdc_project_estimation_id_hdc_estimation'
  ) THEN
    ALTER TABLE hdc_project ADD CONSTRAINT fk_hdc_project_estimation_id_hdc_estimation FOREIGN KEY(estimation_id) REFERENCES hdc_estimation (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_purchase'::regclass
      AND conname = 'fk_hdc_purchase_material_id_hdc_material'
  ) THEN
    ALTER TABLE hdc_purchase ADD CONSTRAINT fk_hdc_purchase_material_id_hdc_material FOREIGN KEY(material_id) REFERENCES hdc_material (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_purchase'::regclass
      AND conname = 'fk_hdc_purchase_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_purchase ADD CONSTRAINT fk_hdc_purchase_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_purchase'::regclass
      AND conname = 'fk_hdc_purchase_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_purchase ADD CONSTRAINT fk_hdc_purchase_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_purchase_v2'::regclass
      AND conname = 'fk_hdc_purchase_v2_category_id_hdc_material_category'
  ) THEN
    ALTER TABLE hdc_purchase_v2 ADD CONSTRAINT fk_hdc_purchase_v2_category_id_hdc_material_category FOREIGN KEY(category_id) REFERENCES hdc_material_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_purchase_v2'::regclass
      AND conname = 'fk_hdc_purchase_v2_material_id_hdc_material_v2'
  ) THEN
    ALTER TABLE hdc_purchase_v2 ADD CONSTRAINT fk_hdc_purchase_v2_material_id_hdc_material_v2 FOREIGN KEY(material_id) REFERENCES hdc_material_v2 (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_purchase_v2'::regclass
      AND conname = 'fk_hdc_purchase_v2_supplier_id_hdc_supplier'
  ) THEN
    ALTER TABLE hdc_purchase_v2 ADD CONSTRAINT fk_hdc_purchase_v2_supplier_id_hdc_supplier FOREIGN KEY(supplier_id) REFERENCES hdc_supplier (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_expense'::regclass
      AND conname = 'fk_hdc_shared_expense_cf_entry_id_hdc_cash_flow_entry'
  ) THEN
    ALTER TABLE hdc_shared_expense ADD CONSTRAINT fk_hdc_shared_expense_cf_entry_id_hdc_cash_flow_entry FOREIGN KEY(cf_entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_expense'::regclass
      AND conname = 'fk_hdc_shared_expense_paid_from_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_shared_expense ADD CONSTRAINT fk_hdc_shared_expense_paid_from_account_id_hdc_account FOREIGN KEY(paid_from_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_expense'::regclass
      AND conname = 'fk_hdc_shared_expense_payer_party_id_hdc_shared_party'
  ) THEN
    ALTER TABLE hdc_shared_expense ADD CONSTRAINT fk_hdc_shared_expense_payer_party_id_hdc_shared_party FOREIGN KEY(payer_party_id) REFERENCES hdc_shared_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_expense'::regclass
      AND conname = 'fk_hdc_shared_expense_txn_id_hdc_account_txn'
  ) THEN
    ALTER TABLE hdc_shared_expense ADD CONSTRAINT fk_hdc_shared_expense_txn_id_hdc_account_txn FOREIGN KEY(txn_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_party'::regclass
      AND conname = 'fk_hdc_shared_party_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_shared_party ADD CONSTRAINT fk_hdc_shared_party_account_id_hdc_account FOREIGN KEY(account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_settlement'::regclass
      AND conname = 'fk_hdc_shared_settlement_cf_entry_id_hdc_cash_flow_entr'
  ) THEN
    ALTER TABLE hdc_shared_settlement ADD CONSTRAINT fk_hdc_shared_settlement_cf_entry_id_hdc_cash_flow_entr FOREIGN KEY(cf_entry_id) REFERENCES hdc_cash_flow_entry (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_settlement'::regclass
      AND conname = 'fk_hdc_shared_settlement_from_party_id_hdc_shared_party'
  ) THEN
    ALTER TABLE hdc_shared_settlement ADD CONSTRAINT fk_hdc_shared_settlement_from_party_id_hdc_shared_party FOREIGN KEY(from_party_id) REFERENCES hdc_shared_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_settlement'::regclass
      AND conname = 'fk_hdc_shared_settlement_to_account_id_hdc_account'
  ) THEN
    ALTER TABLE hdc_shared_settlement ADD CONSTRAINT fk_hdc_shared_settlement_to_account_id_hdc_account FOREIGN KEY(to_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_settlement'::regclass
      AND conname = 'fk_hdc_shared_settlement_to_party_id_hdc_shared_party'
  ) THEN
    ALTER TABLE hdc_shared_settlement ADD CONSTRAINT fk_hdc_shared_settlement_to_party_id_hdc_shared_party FOREIGN KEY(to_party_id) REFERENCES hdc_shared_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_settlement'::regclass
      AND conname = 'fk_hdc_shared_settlement_txn_id_hdc_account_txn'
  ) THEN
    ALTER TABLE hdc_shared_settlement ADD CONSTRAINT fk_hdc_shared_settlement_txn_id_hdc_account_txn FOREIGN KEY(txn_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_share'::regclass
      AND conname = 'fk_hdc_shared_share_expense_id_hdc_shared_expense'
  ) THEN
    ALTER TABLE hdc_shared_share ADD CONSTRAINT fk_hdc_shared_share_expense_id_hdc_shared_expense FOREIGN KEY(expense_id) REFERENCES hdc_shared_expense (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_shared_share'::regclass
      AND conname = 'fk_hdc_shared_share_party_id_hdc_shared_party'
  ) THEN
    ALTER TABLE hdc_shared_share ADD CONSTRAINT fk_hdc_shared_share_party_id_hdc_shared_party FOREIGN KEY(party_id) REFERENCES hdc_shared_party (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_staff_allowance'::regclass
      AND conname = 'fk_hdc_staff_allowance_category_id_hdc_allowance_catego'
  ) THEN
    ALTER TABLE hdc_staff_allowance ADD CONSTRAINT fk_hdc_staff_allowance_category_id_hdc_allowance_catego FOREIGN KEY(category_id) REFERENCES hdc_allowance_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_staff_allowance'::regclass
      AND conname = 'fk_hdc_staff_allowance_staff_id_hdc_office_staff'
  ) THEN
    ALTER TABLE hdc_staff_allowance ADD CONSTRAINT fk_hdc_staff_allowance_staff_id_hdc_office_staff FOREIGN KEY(staff_id) REFERENCES hdc_office_staff (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_stage'::regclass
      AND conname = 'fk_hdc_stage_assigned_subcontractor_id_hdc_subcontracto'
  ) THEN
    ALTER TABLE hdc_stage ADD CONSTRAINT fk_hdc_stage_assigned_subcontractor_id_hdc_subcontracto FOREIGN KEY(assigned_subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_stage'::regclass
      AND conname = 'fk_hdc_stage_definition_id_hdc_stage_definition'
  ) THEN
    ALTER TABLE hdc_stage ADD CONSTRAINT fk_hdc_stage_definition_id_hdc_stage_definition FOREIGN KEY(definition_id) REFERENCES hdc_stage_definition (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_stage'::regclass
      AND conname = 'fk_hdc_stage_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_stage ADD CONSTRAINT fk_hdc_stage_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_stage_definition'::regclass
      AND conname = 'fk_hdc_stage_definition_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_stage_definition ADD CONSTRAINT fk_hdc_stage_definition_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_stage_drawing'::regclass
      AND conname = 'fk_hdc_stage_drawing_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_stage_drawing ADD CONSTRAINT fk_hdc_stage_drawing_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_stage_rate_history'::regclass
      AND conname = 'fk_hdc_stage_rate_history_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_stage_rate_history ADD CONSTRAINT fk_hdc_stage_rate_history_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_attendance_subcontractor_id_hdc_subc'
  ) THEN
    ALTER TABLE hdc_subcontract_attendance ADD CONSTRAINT fk_hdc_subcontract_attendance_subcontractor_id_hdc_subc FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_event'::regclass
      AND conname = 'fk_hdc_subcontract_event_actor_user_id_hdc_user'
  ) THEN
    ALTER TABLE hdc_subcontract_event ADD CONSTRAINT fk_hdc_subcontract_event_actor_user_id_hdc_user FOREIGN KEY(actor_user_id) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_event'::regclass
      AND conname = 'fk_hdc_subcontract_event_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_subcontract_event ADD CONSTRAINT fk_hdc_subcontract_event_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_event'::regclass
      AND conname = 'fk_hdc_subcontract_event_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_subcontract_event ADD CONSTRAINT fk_hdc_subcontract_event_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_event'::regclass
      AND conname = 'fk_hdc_subcontract_event_subcontractor_id_hdc_subcontra'
  ) THEN
    ALTER TABLE hdc_subcontract_event ADD CONSTRAINT fk_hdc_subcontract_event_subcontractor_id_hdc_subcontra FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_labour_attendance_project_id_hdc_pro'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_attendance ADD CONSTRAINT fk_hdc_subcontract_labour_attendance_project_id_hdc_pro FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_labour_attendance_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_attendance ADD CONSTRAINT fk_hdc_subcontract_labour_attendance_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_labour_attendance_subcontractor_id_h'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_attendance ADD CONSTRAINT fk_hdc_subcontract_labour_attendance_subcontractor_id_h FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_labour_attendance_worker_id_hdc_subc'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_attendance ADD CONSTRAINT fk_hdc_subcontract_labour_attendance_worker_id_hdc_subc FOREIGN KEY(worker_id) REFERENCES hdc_subcontract_labour_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_payment'::regclass
      AND conname = 'fk_hdc_subcontract_labour_payment_subcontractor_id_hdc_'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_payment ADD CONSTRAINT fk_hdc_subcontract_labour_payment_subcontractor_id_hdc_ FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_payment'::regclass
      AND conname = 'fk_hdc_subcontract_labour_payment_worker_id_hdc_subcont'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_payment ADD CONSTRAINT fk_hdc_subcontract_labour_payment_worker_id_hdc_subcont FOREIGN KEY(worker_id) REFERENCES hdc_subcontract_labour_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_labour_worker'::regclass
      AND conname = 'fk_hdc_subcontract_labour_worker_subcontractor_id_hdc_s'
  ) THEN
    ALTER TABLE hdc_subcontract_labour_worker ADD CONSTRAINT fk_hdc_subcontract_labour_worker_subcontractor_id_hdc_s FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_payment'::regclass
      AND conname = 'fk_hdc_subcontract_payment_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_subcontract_payment ADD CONSTRAINT fk_hdc_subcontract_payment_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_payment'::regclass
      AND conname = 'fk_hdc_subcontract_payment_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_subcontract_payment ADD CONSTRAINT fk_hdc_subcontract_payment_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_payment'::regclass
      AND conname = 'fk_hdc_subcontract_payment_subcontractor_id_hdc_subcont'
  ) THEN
    ALTER TABLE hdc_subcontract_payment ADD CONSTRAINT fk_hdc_subcontract_payment_subcontractor_id_hdc_subcont FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_team_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_team_attendance_project_id_hdc_proje'
  ) THEN
    ALTER TABLE hdc_subcontract_team_attendance ADD CONSTRAINT fk_hdc_subcontract_team_attendance_project_id_hdc_proje FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_team_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_team_attendance_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_subcontract_team_attendance ADD CONSTRAINT fk_hdc_subcontract_team_attendance_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontract_team_attendance'::regclass
      AND conname = 'fk_hdc_subcontract_team_attendance_subcontractor_id_hdc'
  ) THEN
    ALTER TABLE hdc_subcontract_team_attendance ADD CONSTRAINT fk_hdc_subcontract_team_attendance_subcontractor_id_hdc FOREIGN KEY(subcontractor_id) REFERENCES hdc_subcontractor (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontractor'::regclass
      AND conname = 'fk_hdc_subcontractor_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_subcontractor ADD CONSTRAINT fk_hdc_subcontractor_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_subcontractor'::regclass
      AND conname = 'fk_hdc_subcontractor_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_subcontractor ADD CONSTRAINT fk_hdc_subcontractor_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_supplier_category'::regclass
      AND conname = 'fk_hdc_supplier_category_category_id_hdc_material_categ'
  ) THEN
    ALTER TABLE hdc_supplier_category ADD CONSTRAINT fk_hdc_supplier_category_category_id_hdc_material_categ FOREIGN KEY(category_id) REFERENCES hdc_material_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_supplier_category'::regclass
      AND conname = 'fk_hdc_supplier_category_supplier_id_hdc_supplier'
  ) THEN
    ALTER TABLE hdc_supplier_category ADD CONSTRAINT fk_hdc_supplier_category_supplier_id_hdc_supplier FOREIGN KEY(supplier_id) REFERENCES hdc_supplier (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_supplier_ledger'::regclass
      AND conname = 'fk_hdc_supplier_ledger_supplier_id_hdc_supplier'
  ) THEN
    ALTER TABLE hdc_supplier_ledger ADD CONSTRAINT fk_hdc_supplier_ledger_supplier_id_hdc_supplier FOREIGN KEY(supplier_id) REFERENCES hdc_supplier (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_supplier_site'::regclass
      AND conname = 'fk_hdc_supplier_site_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_supplier_site ADD CONSTRAINT fk_hdc_supplier_site_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_supplier_site'::regclass
      AND conname = 'fk_hdc_supplier_site_supplier_id_hdc_supplier'
  ) THEN
    ALTER TABLE hdc_supplier_site ADD CONSTRAINT fk_hdc_supplier_site_supplier_id_hdc_supplier FOREIGN KEY(supplier_id) REFERENCES hdc_supplier (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_time_entry'::regclass
      AND conname = 'fk_hdc_time_entry_attendance_day_id_hdc_attendance_day'
  ) THEN
    ALTER TABLE hdc_time_entry ADD CONSTRAINT fk_hdc_time_entry_attendance_day_id_hdc_attendance_day FOREIGN KEY(attendance_day_id) REFERENCES hdc_attendance_day (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_time_entry'::regclass
      AND conname = 'fk_hdc_time_entry_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_time_entry ADD CONSTRAINT fk_hdc_time_entry_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_time_entry'::regclass
      AND conname = 'fk_hdc_time_entry_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_time_entry ADD CONSTRAINT fk_hdc_time_entry_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_time_entry'::regclass
      AND conname = 'fk_hdc_time_entry_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_time_entry ADD CONSTRAINT fk_hdc_time_entry_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool'::regclass
      AND conname = 'fk_hdc_tool_category_id_hdc_tool_category'
  ) THEN
    ALTER TABLE hdc_tool ADD CONSTRAINT fk_hdc_tool_category_id_hdc_tool_category FOREIGN KEY(category_id) REFERENCES hdc_tool_category (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit'::regclass
      AND conname = 'fk_hdc_tool_audit_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_audit ADD CONSTRAINT fk_hdc_tool_audit_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit'::regclass
      AND conname = 'fk_hdc_tool_audit_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_tool_audit ADD CONSTRAINT fk_hdc_tool_audit_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit'::regclass
      AND conname = 'fk_hdc_tool_audit_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_tool_audit ADD CONSTRAINT fk_hdc_tool_audit_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit_line'::regclass
      AND conname = 'fk_hdc_tool_audit_line_adjusted_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_audit_line ADD CONSTRAINT fk_hdc_tool_audit_line_adjusted_by_hdc_user FOREIGN KEY(adjusted_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit_line'::regclass
      AND conname = 'fk_hdc_tool_audit_line_audit_id_hdc_tool_audit'
  ) THEN
    ALTER TABLE hdc_tool_audit_line ADD CONSTRAINT fk_hdc_tool_audit_line_audit_id_hdc_tool_audit FOREIGN KEY(audit_id) REFERENCES hdc_tool_audit (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit_line'::regclass
      AND conname = 'fk_hdc_tool_audit_line_scrap_id_hdc_tool_scrap'
  ) THEN
    ALTER TABLE hdc_tool_audit_line ADD CONSTRAINT fk_hdc_tool_audit_line_scrap_id_hdc_tool_scrap FOREIGN KEY(scrap_id) REFERENCES hdc_tool_scrap (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_audit_line'::regclass
      AND conname = 'fk_hdc_tool_audit_line_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_audit_line ADD CONSTRAINT fk_hdc_tool_audit_line_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_movement_log'::regclass
      AND conname = 'fk_hdc_tool_movement_log_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_movement_log ADD CONSTRAINT fk_hdc_tool_movement_log_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_movement_log'::regclass
      AND conname = 'fk_hdc_tool_movement_log_return_id_hdc_tool_rental_retu'
  ) THEN
    ALTER TABLE hdc_tool_movement_log ADD CONSTRAINT fk_hdc_tool_movement_log_return_id_hdc_tool_rental_retu FOREIGN KEY(return_id) REFERENCES hdc_tool_rental_return (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_movement_log'::regclass
      AND conname = 'fk_hdc_tool_movement_log_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_movement_log ADD CONSTRAINT fk_hdc_tool_movement_log_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_movement_log'::regclass
      AND conname = 'fk_hdc_tool_movement_log_transfer_id_hdc_tool_rental_tr'
  ) THEN
    ALTER TABLE hdc_tool_movement_log ADD CONSTRAINT fk_hdc_tool_movement_log_transfer_id_hdc_tool_rental_tr FOREIGN KEY(transfer_id) REFERENCES hdc_tool_rental_transfer (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_purchase'::regclass
      AND conname = 'fk_hdc_tool_purchase_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_purchase ADD CONSTRAINT fk_hdc_tool_purchase_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_purchase'::regclass
      AND conname = 'fk_hdc_tool_purchase_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_purchase ADD CONSTRAINT fk_hdc_tool_purchase_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental'::regclass
      AND conname = 'fk_hdc_tool_rental_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_rental ADD CONSTRAINT fk_hdc_tool_rental_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental'::regclass
      AND conname = 'fk_hdc_tool_rental_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_tool_rental ADD CONSTRAINT fk_hdc_tool_rental_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental'::regclass
      AND conname = 'fk_hdc_tool_rental_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_tool_rental ADD CONSTRAINT fk_hdc_tool_rental_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental'::regclass
      AND conname = 'fk_hdc_tool_rental_voided_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_rental ADD CONSTRAINT fk_hdc_tool_rental_voided_by_hdc_user FOREIGN KEY(voided_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_account_txn'::regclass
      AND conname = 'fk_hdc_tool_rental_account_txn_account_txn_id_hdc_accou'
  ) THEN
    ALTER TABLE hdc_tool_rental_account_txn ADD CONSTRAINT fk_hdc_tool_rental_account_txn_account_txn_id_hdc_accou FOREIGN KEY(account_txn_id) REFERENCES hdc_account_txn (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_account_txn'::regclass
      AND conname = 'fk_hdc_tool_rental_account_txn_payment_id_hdc_tool_rent'
  ) THEN
    ALTER TABLE hdc_tool_rental_account_txn ADD CONSTRAINT fk_hdc_tool_rental_account_txn_payment_id_hdc_tool_rent FOREIGN KEY(payment_id) REFERENCES hdc_tool_rental_payment (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_discount'::regclass
      AND conname = 'fk_hdc_tool_rental_discount_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_rental_discount ADD CONSTRAINT fk_hdc_tool_rental_discount_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_discount'::regclass
      AND conname = 'fk_hdc_tool_rental_discount_payment_id_hdc_tool_rental_'
  ) THEN
    ALTER TABLE hdc_tool_rental_discount ADD CONSTRAINT fk_hdc_tool_rental_discount_payment_id_hdc_tool_rental_ FOREIGN KEY(payment_id) REFERENCES hdc_tool_rental_payment (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_discount'::regclass
      AND conname = 'fk_hdc_tool_rental_discount_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_rental_discount ADD CONSTRAINT fk_hdc_tool_rental_discount_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_discount'::regclass
      AND conname = 'fk_hdc_tool_rental_discount_return_id_hdc_tool_rental_r'
  ) THEN
    ALTER TABLE hdc_tool_rental_discount ADD CONSTRAINT fk_hdc_tool_rental_discount_return_id_hdc_tool_rental_r FOREIGN KEY(return_id) REFERENCES hdc_tool_rental_return (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_item'::regclass
      AND conname = 'fk_hdc_tool_rental_item_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_rental_item ADD CONSTRAINT fk_hdc_tool_rental_item_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_item'::regclass
      AND conname = 'fk_hdc_tool_rental_item_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_rental_item ADD CONSTRAINT fk_hdc_tool_rental_item_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_payment'::regclass
      AND conname = 'fk_hdc_tool_rental_payment_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_rental_payment ADD CONSTRAINT fk_hdc_tool_rental_payment_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_payment'::regclass
      AND conname = 'fk_hdc_tool_rental_payment_received_to_account_id_hdc_a'
  ) THEN
    ALTER TABLE hdc_tool_rental_payment ADD CONSTRAINT fk_hdc_tool_rental_payment_received_to_account_id_hdc_a FOREIGN KEY(received_to_account_id) REFERENCES hdc_account (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_payment'::regclass
      AND conname = 'fk_hdc_tool_rental_payment_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_rental_payment ADD CONSTRAINT fk_hdc_tool_rental_payment_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_payment'::regclass
      AND conname = 'fk_hdc_tool_rental_payment_return_id_hdc_tool_rental_re'
  ) THEN
    ALTER TABLE hdc_tool_rental_payment ADD CONSTRAINT fk_hdc_tool_rental_payment_return_id_hdc_tool_rental_re FOREIGN KEY(return_id) REFERENCES hdc_tool_rental_return (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_return'::regclass
      AND conname = 'fk_hdc_tool_rental_return_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_rental_return ADD CONSTRAINT fk_hdc_tool_rental_return_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_return'::regclass
      AND conname = 'fk_hdc_tool_rental_return_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_rental_return ADD CONSTRAINT fk_hdc_tool_rental_return_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_return_item'::regclass
      AND conname = 'fk_hdc_tool_rental_return_item_rental_item_id_hdc_tool_'
  ) THEN
    ALTER TABLE hdc_tool_rental_return_item ADD CONSTRAINT fk_hdc_tool_rental_return_item_rental_item_id_hdc_tool_ FOREIGN KEY(rental_item_id) REFERENCES hdc_tool_rental_item (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_return_item'::regclass
      AND conname = 'fk_hdc_tool_rental_return_item_return_id_hdc_tool_renta'
  ) THEN
    ALTER TABLE hdc_tool_rental_return_item ADD CONSTRAINT fk_hdc_tool_rental_return_item_return_id_hdc_tool_renta FOREIGN KEY(return_id) REFERENCES hdc_tool_rental_return (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_return_item'::regclass
      AND conname = 'fk_hdc_tool_rental_return_item_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_rental_return_item ADD CONSTRAINT fk_hdc_tool_rental_return_item_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_from_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_from_project_id_hdc_project FOREIGN KEY(from_project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_from_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_from_stage_id_hdc_stage FOREIGN KEY(from_stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_to_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_to_project_id_hdc_project FOREIGN KEY(to_project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_to_rental_id_hdc_tool_renta'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_to_rental_id_hdc_tool_renta FOREIGN KEY(to_rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_to_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer ADD CONSTRAINT fk_hdc_tool_rental_transfer_to_stage_id_hdc_stage FOREIGN KEY(to_stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer_item'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_item_rental_item_id_hdc_too'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer_item ADD CONSTRAINT fk_hdc_tool_rental_transfer_item_rental_item_id_hdc_too FOREIGN KEY(rental_item_id) REFERENCES hdc_tool_rental_item (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer_item'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_item_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer_item ADD CONSTRAINT fk_hdc_tool_rental_transfer_item_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_rental_transfer_item'::regclass
      AND conname = 'fk_hdc_tool_rental_transfer_item_transfer_id_hdc_tool_r'
  ) THEN
    ALTER TABLE hdc_tool_rental_transfer_item ADD CONSTRAINT fk_hdc_tool_rental_transfer_item_transfer_id_hdc_tool_r FOREIGN KEY(transfer_id) REFERENCES hdc_tool_rental_transfer (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_scrap'::regclass
      AND conname = 'fk_hdc_tool_scrap_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_scrap ADD CONSTRAINT fk_hdc_tool_scrap_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_scrap'::regclass
      AND conname = 'fk_hdc_tool_scrap_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_scrap ADD CONSTRAINT fk_hdc_tool_scrap_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial'::regclass
      AND conname = 'fk_hdc_tool_serial_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_serial ADD CONSTRAINT fk_hdc_tool_serial_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial'::regclass
      AND conname = 'fk_hdc_tool_serial_current_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_serial ADD CONSTRAINT fk_hdc_tool_serial_current_rental_id_hdc_tool_rental FOREIGN KEY(current_rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial'::regclass
      AND conname = 'fk_hdc_tool_serial_current_rental_item_id_hdc_tool_rent'
  ) THEN
    ALTER TABLE hdc_tool_serial ADD CONSTRAINT fk_hdc_tool_serial_current_rental_item_id_hdc_tool_rent FOREIGN KEY(current_rental_item_id) REFERENCES hdc_tool_rental_item (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial'::regclass
      AND conname = 'fk_hdc_tool_serial_tool_id_hdc_tool'
  ) THEN
    ALTER TABLE hdc_tool_serial ADD CONSTRAINT fk_hdc_tool_serial_tool_id_hdc_tool FOREIGN KEY(tool_id) REFERENCES hdc_tool (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial'::regclass
      AND conname = 'fk_hdc_tool_serial_updated_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_serial ADD CONSTRAINT fk_hdc_tool_serial_updated_by_hdc_user FOREIGN KEY(updated_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial_movement'::regclass
      AND conname = 'fk_hdc_tool_serial_movement_created_by_hdc_user'
  ) THEN
    ALTER TABLE hdc_tool_serial_movement ADD CONSTRAINT fk_hdc_tool_serial_movement_created_by_hdc_user FOREIGN KEY(created_by) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial_movement'::regclass
      AND conname = 'fk_hdc_tool_serial_movement_rental_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_serial_movement ADD CONSTRAINT fk_hdc_tool_serial_movement_rental_id_hdc_tool_rental FOREIGN KEY(rental_id) REFERENCES hdc_tool_rental (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial_movement'::regclass
      AND conname = 'fk_hdc_tool_serial_movement_return_id_hdc_tool_rental_r'
  ) THEN
    ALTER TABLE hdc_tool_serial_movement ADD CONSTRAINT fk_hdc_tool_serial_movement_return_id_hdc_tool_rental_r FOREIGN KEY(return_id) REFERENCES hdc_tool_rental_return (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial_movement'::regclass
      AND conname = 'fk_hdc_tool_serial_movement_serial_id_hdc_tool_serial'
  ) THEN
    ALTER TABLE hdc_tool_serial_movement ADD CONSTRAINT fk_hdc_tool_serial_movement_serial_id_hdc_tool_serial FOREIGN KEY(serial_id) REFERENCES hdc_tool_serial (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_tool_serial_movement'::regclass
      AND conname = 'fk_hdc_tool_serial_movement_transfer_id_hdc_tool_rental'
  ) THEN
    ALTER TABLE hdc_tool_serial_movement ADD CONSTRAINT fk_hdc_tool_serial_movement_transfer_id_hdc_tool_rental FOREIGN KEY(transfer_id) REFERENCES hdc_tool_rental_transfer (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_usage_log_v2'::regclass
      AND conname = 'fk_hdc_usage_log_v2_material_id_hdc_material_v2'
  ) THEN
    ALTER TABLE hdc_usage_log_v2 ADD CONSTRAINT fk_hdc_usage_log_v2_material_id_hdc_material_v2 FOREIGN KEY(material_id) REFERENCES hdc_material_v2 (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_usage_log_v2'::regclass
      AND conname = 'fk_hdc_usage_log_v2_project_id_hdc_project'
  ) THEN
    ALTER TABLE hdc_usage_log_v2 ADD CONSTRAINT fk_hdc_usage_log_v2_project_id_hdc_project FOREIGN KEY(project_id) REFERENCES hdc_project (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_usage_log_v2'::regclass
      AND conname = 'fk_hdc_usage_log_v2_purchase_id_hdc_purchase_v2'
  ) THEN
    ALTER TABLE hdc_usage_log_v2 ADD CONSTRAINT fk_hdc_usage_log_v2_purchase_id_hdc_purchase_v2 FOREIGN KEY(purchase_id) REFERENCES hdc_purchase_v2 (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_usage_log_v2'::regclass
      AND conname = 'fk_hdc_usage_log_v2_stage_id_hdc_stage'
  ) THEN
    ALTER TABLE hdc_usage_log_v2 ADD CONSTRAINT fk_hdc_usage_log_v2_stage_id_hdc_stage FOREIGN KEY(stage_id) REFERENCES hdc_stage (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_user_activity'::regclass
      AND conname = 'fk_hdc_user_activity_user_id_hdc_user'
  ) THEN
    ALTER TABLE hdc_user_activity ADD CONSTRAINT fk_hdc_user_activity_user_id_hdc_user FOREIGN KEY(user_id) REFERENCES hdc_user (id);
  END IF;
END;
$hdc$;

DO $hdc$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.hdc_worker_rate'::regclass
      AND conname = 'fk_hdc_worker_rate_worker_id_hdc_worker'
  ) THEN
    ALTER TABLE hdc_worker_rate ADD CONSTRAINT fk_hdc_worker_rate_worker_id_hdc_worker FOREIGN KEY(worker_id) REFERENCES hdc_worker (id);
  END IF;
END;
$hdc$;


-- Row Level Security: deny direct Data-API access (app uses owner connection).
ALTER TABLE hdc_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_account_intent_rule ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_account_reconciliation ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_account_txn ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_activity_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_alert ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_allowance_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_attendance ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_attendance_day ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_attendance_mark ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_day_lock ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_day_position ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_flow_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_flow_entry ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_flow_entry_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_flow_entry_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_flow_party ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_cash_flow_subcategory ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_custom_formula ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_delivery ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_estimation ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_estimation_stage ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_expense ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_expense_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_labour_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_labour_rate_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_loan ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_loan_movement ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_material ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_material_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_material_classification ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_material_subcategory ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_material_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_material_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_office_expense ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_office_expense_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_office_staff ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_office_staff_attendance ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_office_staff_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_owner_payment ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_party_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_payroll_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_payroll_run ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_personal_expense ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_personal_expense_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_project ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_purchase ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_purchase_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_runtime_flag ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_shared_expense ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_shared_party ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_shared_settlement ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_shared_share ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_staff_allowance ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_stage ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_stage_definition ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_stage_drawing ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_stage_rate_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_attendance ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_labour_attendance ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_labour_payment ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_labour_worker ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_payment ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontract_team_attendance ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_subcontractor ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_supplier ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_supplier_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_supplier_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_supplier_site ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_time_entry ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_audit_line ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_category ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_movement_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_purchase ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_account_txn ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_discount ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_payment ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_return ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_return_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_transfer ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_rental_transfer_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_scrap ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_serial ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_tool_serial_movement ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_usage_log_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_user ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_user_activity ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_worker ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_worker_rate ENABLE ROW LEVEL SECURITY;
ALTER TABLE hdc_worker_trade ENABLE ROW LEVEL SECURITY;

-- Additional PostgreSQL indexes for upgraded HDC databases.
CREATE UNIQUE INDEX IF NOT EXISTS uq_hdc_account_name_active_ci ON hdc_account(lower(trim(name))) WHERE is_void = FALSE;

CREATE INDEX IF NOT EXISTS idx_hdc_accrec_account_date ON hdc_account_reconciliation(account_id, reconciliation_date);

CREATE INDEX IF NOT EXISTS idx_hdc_account_txn_exec_date_id ON hdc_account_txn(executed_by_account_id, date, id);

CREATE INDEX IF NOT EXISTS idx_hdc_account_txn_from_date_id ON hdc_account_txn(from_account_id, date, id);

CREATE INDEX IF NOT EXISTS idx_hdc_account_txn_group_id ON hdc_account_txn(group_id);

CREATE INDEX IF NOT EXISTS idx_hdc_account_txn_reference_id ON hdc_account_txn(reference_id);

CREATE INDEX IF NOT EXISTS idx_hdc_account_txn_stage_date_id ON hdc_account_txn(stage_id, date, id);

CREATE INDEX IF NOT EXISTS idx_hdc_account_txn_to_date_id ON hdc_account_txn(to_account_id, date, id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_hdc_account_txn_source ON hdc_account_txn(source_type, source_id) WHERE source_type IS NOT NULL AND source_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_activity_log_created_at ON hdc_activity_log(created_at, id);

CREATE INDEX IF NOT EXISTS idx_activity_log_entity ON hdc_activity_log(entity_type, entity_id, created_at, id);

CREATE INDEX IF NOT EXISTS idx_activity_log_user_created ON hdc_activity_log(user_id, created_at, id);

CREATE INDEX IF NOT EXISTS idx_hdc_cdp_account ON hdc_cash_day_position(account_id, position_date);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_account ON hdc_cash_flow_entry(account_id, date_posted);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_category ON hdc_cash_flow_entry(category_id);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_date ON hdc_cash_flow_entry(date_posted, id);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_direction ON hdc_cash_flow_entry(direction, is_void);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_project ON hdc_cash_flow_entry(project_id);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_tx ON hdc_cash_flow_entry(account_tx_id);

CREATE INDEX IF NOT EXISTS idx_hdc_cfe_audit_entry ON hdc_cash_flow_entry_audit(entry_id, id);

CREATE INDEX IF NOT EXISTS idx_hdc_cfei_entry ON hdc_cash_flow_entry_item(entry_id, sort_order);

CREATE INDEX IF NOT EXISTS idx_hdc_cfei_subcategory ON hdc_cash_flow_entry_item(subcategory_id);

CREATE INDEX IF NOT EXISTS idx_delivery_mat_scope ON hdc_delivery(material_id, project_id, stage_id, created_at, id);

CREATE INDEX IF NOT EXISTS idx_expense_project_date ON hdc_expense(project_id, date, id);

CREATE INDEX IF NOT EXISTS idx_expense_stage_date ON hdc_expense(stage_id, date, id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_expense_category_name_ci ON hdc_expense_category(lower(trim(name)));

CREATE INDEX IF NOT EXISTS idx_hdc_loan_direction ON hdc_loan(direction, status);

CREATE INDEX IF NOT EXISTS idx_hdc_loan_due ON hdc_loan(due_date);

CREATE INDEX IF NOT EXISTS idx_hdc_loan_party ON hdc_loan(party_name, status);

CREATE INDEX IF NOT EXISTS idx_hdc_loan_movement_entry ON hdc_loan_movement(cash_flow_entry_id);

CREATE INDEX IF NOT EXISTS idx_hdc_loan_movement_loan ON hdc_loan_movement(loan_id, date, id);

CREATE INDEX IF NOT EXISTS idx_hdc_loan_movement_txn ON hdc_loan_movement(account_txn_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_material_category_name_ci ON hdc_material_category(lower(trim(name))) WHERE is_void = FALSE;

CREATE INDEX IF NOT EXISTS idx_material_v2_category ON hdc_material_v2(category_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_material_v2_name_ci ON hdc_material_v2(lower(trim(name))) WHERE is_void = FALSE;

CREATE INDEX IF NOT EXISTS idx_office_expense_date ON hdc_office_expense(date, id);

CREATE INDEX IF NOT EXISTS idx_office_expense_staff_ledger ON hdc_office_expense(office_staff_ledger_id, office_staff_id, date);

CREATE UNIQUE INDEX IF NOT EXISTS uq_office_staff_code_idx ON hdc_office_staff(staff_code);

CREATE UNIQUE INDEX IF NOT EXISTS uq_office_staff_attendance_staff_date_idx ON hdc_office_staff_attendance(staff_id, date);

CREATE INDEX IF NOT EXISTS idx_office_staff_ledger_staff_date ON hdc_office_staff_ledger(staff_id, date, id);

CREATE INDEX IF NOT EXISTS idx_owner_payment_project_date ON hdc_owner_payment(project_id, date, id);

CREATE INDEX IF NOT EXISTS idx_purchase_project_date ON hdc_purchase(project_id, date, id);

CREATE INDEX IF NOT EXISTS idx_purchase_v2_category ON hdc_purchase_v2(category_id);

CREATE INDEX IF NOT EXISTS idx_purchase_v2_mat_date ON hdc_purchase_v2(material_id, created_at, id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_stage_definition_project_name_idx ON hdc_stage_definition(project_id, name);

CREATE INDEX IF NOT EXISTS idx_sub_event_sub_time ON hdc_subcontract_event(subcontractor_id, created_at, id);

CREATE INDEX IF NOT EXISTS idx_sub_labour_sub_time ON hdc_subcontract_labour_attendance(subcontractor_id, date, id);

CREATE INDEX IF NOT EXISTS idx_sub_labour_worker_time ON hdc_subcontract_labour_attendance(worker_id, date, id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_sub_labour_sub_stage_worker_or_bulk_date ON hdc_subcontract_labour_attendance(subcontractor_id, stage_id, COALESCE(worker_id, -1), date);

CREATE UNIQUE INDEX IF NOT EXISTS uq_sub_labour_sub_worker_daily ON hdc_subcontract_labour_attendance(subcontractor_id, worker_id, date) WHERE worker_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_sub_lab_pay_worker_time ON hdc_subcontract_labour_payment(worker_id, date, id);

CREATE INDEX IF NOT EXISTS idx_sub_payment_sub_date ON hdc_subcontract_payment(subcontractor_id, date, id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_subcontractor_code_idx ON hdc_subcontractor(subcontractor_code);

CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_name_ci ON hdc_supplier(lower(trim(name))) WHERE is_void = FALSE;

CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_category_pair ON hdc_supplier_category(supplier_id, category_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_supplier_site_pair ON hdc_supplier_site(supplier_id, project_id);

CREATE INDEX IF NOT EXISTS idx_time_entry_active_project_checkin ON hdc_time_entry(project_id, check_in, id) WHERE is_void = FALSE;

CREATE INDEX IF NOT EXISTS idx_time_entry_active_worker_checkin ON hdc_time_entry(worker_id, check_in, id) WHERE is_void = FALSE;

CREATE UNIQUE INDEX IF NOT EXISTS uq_time_entry_active_key ON hdc_time_entry(worker_id, project_id, stage_id, check_in) WHERE is_void = FALSE;

CREATE UNIQUE INDEX IF NOT EXISTS uq_time_entry_active_worker_checkin ON hdc_time_entry(worker_id, check_in) WHERE is_void = FALSE;

CREATE INDEX IF NOT EXISTS idx_tool_audit_date ON hdc_tool_audit(audit_date, id);

CREATE INDEX IF NOT EXISTS idx_tool_audit_location ON hdc_tool_audit(loc_type, project_id, status);

CREATE INDEX IF NOT EXISTS idx_tool_audit_line_audit ON hdc_tool_audit_line(audit_id, tool_id);

CREATE INDEX IF NOT EXISTS idx_tool_audit_line_tool ON hdc_tool_audit_line(tool_id, status);

CREATE INDEX IF NOT EXISTS idx_tool_movement_rental ON hdc_tool_movement_log(rental_id);

CREATE INDEX IF NOT EXISTS idx_tool_movement_tool_time ON hdc_tool_movement_log(tool_id, timestamp, id);

CREATE INDEX IF NOT EXISTS idx_tool_purchase_date ON hdc_tool_purchase(purchase_date, id);

CREATE INDEX IF NOT EXISTS idx_tool_purchase_tool_date ON hdc_tool_purchase(tool_id, purchase_date);

CREATE INDEX IF NOT EXISTS idx_tool_rental_customer ON hdc_tool_rental(customer_name);

CREATE INDEX IF NOT EXISTS idx_tool_rental_date ON hdc_tool_rental(rental_date, id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_project ON hdc_tool_rental(project_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_status ON hdc_tool_rental(status);

CREATE INDEX IF NOT EXISTS idx_tool_rental_acct_txn_acct ON hdc_tool_rental_account_txn(account_txn_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_acct_txn_payment ON hdc_tool_rental_account_txn(payment_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_discount_payment ON hdc_tool_rental_discount(payment_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_discount_rental ON hdc_tool_rental_discount(rental_id, discount_date);

CREATE INDEX IF NOT EXISTS idx_tool_rental_item_rental ON hdc_tool_rental_item(rental_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_item_tool ON hdc_tool_rental_item(tool_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_payment_recv_acc ON hdc_tool_rental_payment(received_to_account_id);

CREATE INDEX IF NOT EXISTS idx_tool_rental_payment_rental ON hdc_tool_rental_payment(rental_id, payment_date);

CREATE INDEX IF NOT EXISTS idx_tool_transfer_rental ON hdc_tool_rental_transfer(rental_id, transfer_date);

CREATE INDEX IF NOT EXISTS idx_tool_transfer_item_rental_item ON hdc_tool_rental_transfer_item(rental_item_id);

CREATE INDEX IF NOT EXISTS idx_tool_transfer_item_tool ON hdc_tool_rental_transfer_item(tool_id);

CREATE INDEX IF NOT EXISTS idx_tool_transfer_item_transfer ON hdc_tool_rental_transfer_item(transfer_id);

CREATE INDEX IF NOT EXISTS idx_tool_scrap_date ON hdc_tool_scrap(scrap_date, id);

CREATE INDEX IF NOT EXISTS idx_tool_scrap_tool_date ON hdc_tool_scrap(tool_id, scrap_date);

CREATE INDEX IF NOT EXISTS idx_tool_serial_location ON hdc_tool_serial(current_location_label);

CREATE INDEX IF NOT EXISTS idx_tool_serial_rental ON hdc_tool_serial(current_rental_id);

CREATE INDEX IF NOT EXISTS idx_tool_serial_status_store ON hdc_tool_serial(tool_id, status, is_in_store);

CREATE INDEX IF NOT EXISTS idx_tool_serial_tool_store ON hdc_tool_serial(tool_id, is_in_store);

CREATE INDEX IF NOT EXISTS idx_tool_serial_movement_serial ON hdc_tool_serial_movement(serial_id, timestamp);

CREATE INDEX IF NOT EXISTS idx_usage_v2_mat_scope ON hdc_usage_log_v2(material_id, project_id, stage_id, created_at, id);

CREATE INDEX IF NOT EXISTS idx_usage_v2_purchase_scope ON hdc_usage_log_v2(purchase_id, project_id, created_at, id);

CREATE INDEX IF NOT EXISTS idx_user_activity_entity ON hdc_user_activity(entity_type, entity_id, created_at, id);

COMMIT;
