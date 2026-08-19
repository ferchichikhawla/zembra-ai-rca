import { Module } from '@nestjs/common';
import { AppController } from './app.controller';
import { AppService } from './app.service';
import { SlackService } from './slack.service';

@Module({
  imports: [],
  controllers: [AppController],
  providers: [AppService, SlackService],
})
export class AppModule {}
