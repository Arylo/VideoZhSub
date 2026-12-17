CREATE TABLE `best` (
	`line_id` text PRIMARY KEY NOT NULL,
	`engine` text NOT NULL,
	`model_id` text NOT NULL,
	`text` text NOT NULL,
	`score` real,
	`created_at` real NOT NULL,
	`updated_at` real NOT NULL,
	`rev` text
);
--> statement-breakpoint
CREATE INDEX `idx_best_rev` ON `best` (`rev`);--> statement-breakpoint
CREATE TABLE `line` (
	`id` text PRIMARY KEY NOT NULL,
	`src_text` text NOT NULL,
	`src_lang` text NOT NULL,
	`tgt_lang` text NOT NULL,
	`created_at` real NOT NULL,
	`rev` text
);
--> statement-breakpoint
CREATE INDEX `idx_line_rev` ON `line` (`rev`);--> statement-breakpoint
CREATE TABLE `model` (
	`id` text PRIMARY KEY NOT NULL,
	`name` text NOT NULL,
	`label` text NOT NULL,
	`role` text NOT NULL,
	`updated_at` real NOT NULL,
	`rev` text
);
--> statement-breakpoint
CREATE UNIQUE INDEX `model_name_unique` ON `model` (`name`);--> statement-breakpoint
CREATE INDEX `idx_model_rev` ON `model` (`rev`);--> statement-breakpoint
CREATE TABLE `rev` (
	`id` integer PRIMARY KEY AUTOINCREMENT NOT NULL,
	`rev` text NOT NULL,
	`source` text NOT NULL,
	`created_at` integer NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `rev_rev_unique` ON `rev` (`rev`);--> statement-breakpoint
CREATE INDEX `idx_rev_source_id` ON `rev` (`source`,`id`);--> statement-breakpoint
CREATE TABLE `tr` (
	`line_id` text NOT NULL,
	`model_id` text NOT NULL,
	`engine` text NOT NULL,
	`text` text NOT NULL,
	`score` real,
	`created_at` real NOT NULL,
	`updated_at` real NOT NULL,
	`rev` text,
	PRIMARY KEY(`line_id`, `model_id`)
);
--> statement-breakpoint
CREATE INDEX `idx_tr_rev` ON `tr` (`rev`);--> statement-breakpoint
CREATE INDEX `idx_tr_model_updated_at` ON `tr` (`model_id`,`updated_at`);